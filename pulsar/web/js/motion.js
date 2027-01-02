// What makes Pulsar feel alive: pages glide in, a cover flies from where you clicked to the
// page it opens, the player takes on the light of the album art, buttons answer when pressed.
// Styles are in polish.css, choices in Settings > Customize (theme.js). Everything here checks
// motion() first: "calm" only fades, "none" doesn't move at all.

import { frames } from "./pace.js";
import { $, $$, art, zoom } from "./ui.js";
import { motion, look, lookNumber, lookSwitch } from "./theme.js";
import { accentOf } from "./tint.js";

const root = document.documentElement;
const EASE = "cubic-bezier(.2, .8, .2, 1)", OUT = "cubic-bezier(.22, 1, .36, 1)", BACK = "cubic-bezier(.34, 1.7, .5, 1)";
const ms = (n) => n * 100 / lookNumber("speed");
const full = () => motion() === "full";
const some = () => motion() !== "none";
const run = (el, frames, time, more = {}) => el?.animate(frames, { duration: ms(time), easing: OUT, fill: "backwards", ...more });

// ---------- pages ----------
const PARTS = ".hero-text > *, .actions, .page-title, .greeting-row, .chips, .shelf-title, .tile, .card, .t-head, .row, .block, .genre, .feed-item, .lib-item, .lyrics-head, .empty";
let fresh = false, lastPage = "";
/** A page is about to be drawn: its content glides in once it's there. */
export function pageStart(parts) {
  const key = parts[0] === "search" || parts[0] === "settings" ? parts[0] : parts.join("/");  // typing a search isn't a new page
  fresh = key !== lastPage;
  lastPage = key;
}

function enter(main) {
  if (!some()) return;
  const view = main.getBoundingClientRect(), z = zoom();
  const move = full() ? "translateY(14px)" : "none";
  let i = 0;
  for (const el of $$(PARTS, main)) {
    if (i > 44) break;
    if (el.parentElement.closest(".block, .card, .row, .empty")) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || r.bottom < view.top || r.top > view.bottom || r.left > view.right) continue;
    run(el, [{ opacity: 0, transform: move }, { opacity: 1, transform: "none" }], 440, { delay: ms(Math.min(i++ * 16, 320)) });
  }
  const hero = $(".hero .cover", main);
  if (hero && flight && performance.now() - flight.at < 1800 && full()) fly(flight, hero, box(hero, z));
  else if (hero) run(hero, [{ opacity: 0, transform: full() ? "scale(.9)" : "none" }, { opacity: 1, transform: "none" }], 460);
  flight = null;
}

// ---------- a cover flies to the page it opens ----------
let flight = null;
const box = (el, z = zoom()) => { const r = el.getBoundingClientRect(); return { x: r.x / z, y: r.y / z, w: r.width / z, h: r.height / z }; };
function remember(el) {
  const b = el && box(el);
  flight = b?.w && b.h ? { ...b, at: performance.now(), radius: parseFloat(getComputedStyle(el).borderRadius) || 0, round: getComputedStyle(el).borderRadius.includes("%") } : null;
}
document.addEventListener("click", (e) => {
  if (e.button || !e.target.closest) return;
  if (e.target.closest("button:not(.lib-item):not(.tile)")) { flight = null; return; }
  const from = e.target.closest(".card, .lib-item, .tile, .row");
  remember(from && !from.matches(".row") ? $(".cover", from) : null);
}, true);

/** Shows a copy of `el` moving from the box `from` to where `el` is, then `el` itself. */
function fly(from, el, to = box(el), time = 520) {
  if (!to.w || !to.h) return;
  const copy = el.cloneNode(true), style = getComputedStyle(el);
  copy.removeAttribute("id");
  copy.setAttribute("aria-hidden", "true");
  copy.classList.add("flying");
  Object.assign(copy.style, { left: `${to.x}px`, top: `${to.y}px`, width: `${to.w}px`, height: `${to.h}px`, borderRadius: style.borderRadius });
  document.body.append(copy);
  const sx = from.w / to.w, sy = from.h / to.h;
  const corner = from.round ? "50%" : `${from.radius / sx}px`;
  const a = copy.animate([
    { transform: `translate(${from.x - to.x}px, ${from.y - to.y}px) scale(${sx}, ${sy})`, borderRadius: corner },
    { transform: "none", borderRadius: style.borderRadius },
  ], { duration: ms(time), easing: OUT });
  const hide = el.animate([{ opacity: 0 }, { opacity: 0 }], { duration: ms(time) + 60 });
  const done = () => { copy.remove(); hide.cancel(); };
  a.onfinish = done;
  a.oncancel = done;
}

/** The player opens over the page (phones, and designs with a full-page player). Call before,
    then call what it returns once it's open: the small cover grows into the big one. */
export function playerOpens() {
  const small = $("#bar-art"), np = $(".np");
  if (!full() || !small || small.hidden || $(".app").classList.contains("now-open")) return () => {};
  const from = { ...box(small), radius: parseFloat(getComputedStyle(small).borderRadius) || 0 };
  return () => {
    const big = $("#np-art");
    if (!from.w || big.hidden) return;
    if (big.offsetHeight > np.clientHeight * 0.85) return;  // it fills the whole screen (SoundCloud's design): the copy would cover the buttons
    // where it will be once the player has slid in: offsets don't count the slide
    let x = 0, y = 0;
    for (let el = big; el; el = el.offsetParent) { x += el.offsetLeft; y += el.offsetTop; if (el === np) break; if (el !== big && el.scrollTop) y -= el.scrollTop; }
    if (!np.contains(big.offsetParent)) return;
    fly(from, big, { x, y, w: big.offsetWidth, h: big.offsetHeight }, 460);
    const halo = $("#np-halo");
    if (!halo.hidden) run(halo, [{ opacity: 0 }, { opacity: getComputedStyle(halo).opacity }], 500, { delay: ms(260) });
  };
}

// ---------- a new song ----------
let step = 1;
document.addEventListener("click", (e) => {
  const b = e.target.closest?.('[data-ctl="prev"], [data-ctl="next"]');
  if (b) step = b.dataset.ctl === "prev" ? -1 : 1;
}, true);

/** Changes a cover without a hard cut: the old one fades out over the new one. */
export function changeCover(img, src) {
  if (img.getAttribute("src") === src) return;
  const old = !img.hidden && img.getAttribute("src") && some() && img.offsetWidth ? img.cloneNode() : null;
  if (old) {
    old.removeAttribute("id");
    old.setAttribute("aria-hidden", "true");
    old.classList.add("cover-old");
    Object.assign(old.style, { left: `${img.offsetLeft}px`, top: `${img.offsetTop}px`, width: `${img.offsetWidth}px`, height: `${img.offsetHeight}px` });
    $$(".cover-old", img.parentElement).forEach((x) => x.remove());
    img.after(old);
  }
  img.src = src;
  if (!old) return;
  const go = () => {
    const a = run(old, [{ opacity: 1, transform: "none" }, { opacity: 0, transform: full() ? `translateX(${-6 * step}%) scale(.96)` : "none" }], 420, { fill: "forwards" });
    a.onfinish = a.oncancel = () => old.remove();
    if (full()) run(img, [{ transform: `translateX(${6 * step}%) scale(.94)` }, { transform: "none" }], 520);
  };
  (img.decode?.() ?? Promise.resolve()).then(go, go);
}

export function newSong(first) {
  if (first || !some()) return;
  for (const [id, wait] of [["#np-title", 40], ["#np-artist", 90], ["#bar-title", 40], ["#bar-artist", 90]])
    run($(id), [{ opacity: 0, transform: full() ? `translateX(${18 * step}px)` : "none" }, { opacity: 1, transform: "none" }], 460, { delay: ms(wait) });
  step = 1;
}

// ---------- the light of the album art ----------
let tint = null, tintTimer = 0;
const TINTED = ".np, .bar, .lyrics-page, .g-label";  // what shows it: blending it on the whole page works out every style 14 times a song
/** The player's color follows the cover, blending over from the last one. */
export function songColor(app, color, cover) {
  const from = tint;
  tint = color;
  clearInterval(tintTimer);
  const set = (el, v) => (v ? el.style.setProperty("--song-tint", v) : el.style.removeProperty("--song-tint"));
  const blend = (v) => $$(TINTED).forEach((el) => set(el, v));
  if (from && color && some()) {
    let n = 0;
    const steps = 14, tick = () => { n += 1; n >= steps ? (clearInterval(tintTimer), blend(null)) : blend(`color-mix(in oklab, ${color} ${Math.round((n / steps) * 100)}%, ${from})`); };
    blend(from);
    tintTimer = setInterval(tick, 40);
  } else blend(null);
  set(app, color);
  songAccent();
  backdrop(cover);
}
function songAccent() {
  const a = look().accent === "song" ? accentOf(tint, "light" in root.dataset) : null;
  if (!a) { root.style.removeProperty("--song-accent"); root.style.removeProperty("--song-on"); return; }
  root.style.setProperty("--song-accent", a.color);
  root.style.setProperty("--song-on", a.on);
}

const wallpaper = () => { try { return localStorage.getItem("pulsar.wall"); } catch { return null; } };
let backCover = null, shownCover = null, front = 0;
/** The picture behind the panels (Customize > Background). Only loaded when it's used. */
function backdrop(cover = backCover) {
  backCover = cover;
  const halo = $("#np-halo");
  halo.hidden = !cover || root.dataset.hide?.includes("halo") || lookNumber("glow") === 0;
  if (!halo.hidden && halo.getAttribute("src") !== cover) halo.src = cover;
  const box = $("#backdrop"), want = root.dataset.backdrop === "cover" ? cover : root.dataset.backdrop === "picture" ? wallpaper() : null;
  if (want === shownCover) return;
  shownCover = want;
  const imgs = $$("img", box), next = imgs[front ^= 1], old = imgs[front ^ 1];
  if (!want) { imgs.forEach((i) => i.classList.remove("on")); return; }
  next.src = want;
  const show = () => { if (shownCover !== want) return; next.classList.add("on"); old.classList.remove("on"); };
  next.decode().then(show, () => {});
}
addEventListener("pulsar:look", () => { songAccent(); backdrop(); drifting(); });

// The background drifts about 8 pixels a second. As a CSS animation it had the whole window drawn again for
// every turn of the screen, which was most of what Pulsar asked of the graphics card. Moved six times a second
// it looks the same.
const sway = (now, long, off = 0) => { const p = ((now / 1000 + off) / long) % 2, x = p > 1 ? 2 - p : p; return x * x * (3 - 2 * x); };
let endDrift = null, driftOf = "";
function drifting() {
  const kind = full() ? root.dataset.backdrop : "", moves = ["aurora", "cover", "picture"].includes(kind) ? kind : "";
  if (moves === driftOf) return;
  driftOf = moves;
  endDrift?.();
  endDrift = null;
  const box = $("#backdrop"), lights = $$("i", box), pics = $$("img", box);
  for (const el of [...lights, ...pics]) el.style.transform = "";
  if (!moves) return;
  let quick = 1, looked = -1e9;
  endDrift = frames((now) => {
    if (document.hidden) return;
    if (now - looked > 5000) { looked = now; quick = Number(getComputedStyle(root).getPropertyValue("--speed")) || 1; }
    if (moves === "aurora") lights.forEach((el, i) => {
      const k = sway(now, [26, 34, 41][i] * quick, [0, 9, 20][i]);
      el.style.transform = `translate3d(${(-60 + 200 * k).toFixed(2)}%, ${(-40 + 160 * k).toFixed(2)}%, 0) scale(${(10 + 1.8 * k).toFixed(3)})`;  // of its own size, a tenth of what you see
    });
    else {
      const k = sway(now, 48 * quick);
      for (const el of pics) if (el.classList.contains("on")) el.style.transform = `scale(${(14 + 2 * k).toFixed(3)}) rotate(${(-8 + 18 * k).toFixed(3)}deg) translate(${(6 * k).toFixed(2)}px, ${(-5 * k).toFixed(2)}px)`;
    }
  }, 6, { away: 3 });
}
drifting();

// The seaside behind everything (shore.js): small and slow is all it needs. In another window it draws twice a second,
// while a game is on the background is plain, and with less movement it's a picture that follows the clock.
const SEA = 800;  // pixels across, at most
let endSea = null, seaOf = "", tide = 20, turn = 0;
async function seaside() {
  const on = root.dataset.backdrop === "shore", pick = look().shore, key = on ? `${full()}:${pick}` : "";
  if (key === seaOf) return;
  seaOf = key;
  endSea?.();
  endSea = null;
  const mine = ++turn;
  if (!on) return;
  const { shore, hourNow } = await import("./shore.js");
  if (mine !== turn) return;  // another choice was made in the meantime
  const c = $("#backdrop canvas"), g = c.getContext("2d", { alpha: false }), app = $(".app");
  let was = 0;
  const draw = (now) => {
    if (document.hidden || $(".stage:not([hidden], .docked)")) return;  // nobody can see it
    const k = Math.min(1, SEA / innerWidth), W = Math.round(innerWidth * k), H = Math.round(innerHeight * k);
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    tide += Math.min(0.5, (now - was) / 1000);
    was = now;
    shore(g, W, H, tide, hourNow(pick), !!app?.classList.contains("is-playing"));
  };
  if (full()) { endSea = frames(draw, 12, { away: 2, game: 0 }); return; }
  const still = () => draw(performance.now()), again = setInterval(still, 60000);
  addEventListener("resize", still);
  endSea = () => { clearInterval(again); removeEventListener("resize", still); };
  still();
}
addEventListener("pulsar:look", seaside);
seaside();

// ---------- buttons ----------
/** Play and pause swap with a small pop instead of a cut. */
export function swapIcon(svg, href) {
  const use = $("use", svg);
  if (use.getAttribute("href") === href) return;
  use.setAttribute("href", href);
  if (full()) run(svg, [{ transform: "scale(.5) rotate(-20deg)", opacity: 0.2 }, { transform: "none", opacity: 1 }], 300, { easing: BACK });
}

const NUDGE = {
  next: [{ transform: "none" }, { transform: "translateX(5px)" }, { transform: "none" }],
  prev: [{ transform: "none" }, { transform: "translateX(-5px)" }, { transform: "none" }],
  shuffle: [{ transform: "none" }, { transform: "scale(1.2) rotate(8deg)" }, { transform: "none" }],
  repeat: [{ transform: "none" }, { transform: "rotate(180deg)" }, { transform: "rotate(360deg)" }],
};
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("[data-ctl], [data-act='shuffle']");
  const frames = b && NUDGE[b.dataset.ctl ?? b.dataset.act];
  if (frames && full()) $("svg", b)?.animate(frames, { duration: ms(b.dataset.ctl === "repeat" ? 480 : 300), easing: EASE });
});

// A heart you press pops and throws a few sparks (also with the L key).
let lastPress = 0;
for (const type of ["pointerdown", "keydown"]) document.addEventListener(type, () => { lastPress = performance.now(); }, true);
const hop = (svg, frames, time) => run(svg, frames, time, { easing: EASE });
const HEARTS = {  // Settings > Customize > When you like a song
  "": (b) => sparks(b),
  confetti: (b) => { sparks(b); const r = b.getBoundingClientRect(); confetti(26, r.left + r.width / 2, r.top + r.height / 2, 0.55); },
  beat: (b) => $$("svg", b).forEach((s) => hop(s, [1, 1.35, 1, 1.25, 1].map((x) => ({ transform: `scale(${x})` })), 720)),
  float: (b) => {
    const r = b.getBoundingClientRect(), z = zoom();
    for (let i = 0; i < 5; i++) {
      const h = Object.assign(document.createElement("span"), { className: "float-heart", innerHTML: `<svg><use href="#i-heart"/></svg>`, ariaHidden: "true" }), x = (Math.random() - 0.5) * 60;
      h.style.cssText = `left:${(r.left + r.width / 2) / z}px;top:${(r.top + r.height / 2) / z}px`;
      document.body.append(h);
      const go = h.animate([{ transform: "translate(-50%,-50%) scale(.3)", opacity: 0 }, { transform: `translate(calc(-50% + ${x * 0.4}px),-70px) scale(${0.7 + Math.random() * 0.6})`, opacity: 1, offset: 0.35 }, { transform: `translate(calc(-50% + ${x}px),-190px) scale(.6) rotate(${x / 2}deg)`, opacity: 0 }], { duration: ms(1300 + i * 170), delay: i * 70, easing: "ease-out", fill: "both" });
      go.onfinish = go.oncancel = () => h.remove();
    }
  },
  flip: (b) => $$("svg", b).forEach((s) => hop(s, [{ transform: "rotateY(0) scale(1)" }, { transform: "rotateY(360deg) scale(1.4)", offset: 0.6 }, { transform: "rotateY(720deg) scale(1)" }], 900)),
  none: () => {},
};
/** Paper bits thrown from a spot on the screen. */
export function confetti(count = 80, x = innerWidth / 2, y = innerHeight * 0.45, far = 1) {
  if (!full()) return;
  const c = Object.assign(document.createElement("canvas"), { className: "confetti", width: innerWidth, height: innerHeight, ariaHidden: "true" }), g = c.getContext("2d"), beam = getComputedStyle(root).getPropertyValue("--beam").trim() || "#1ed760";
  document.body.append(c);
  const bits = Array.from({ length: count }, (_, i) => { const a = Math.random() * Math.PI * 2, v = (180 + Math.random() * 620) * far; return { x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - 320 * far, r: Math.random() * 6, s: (Math.random() - 0.5) * 14, w: 5 + Math.random() * 6, hue: [beam, "#ffffff", "#ff5d8f", "#ffd166", "#4cc9f0"][i % 5] }; });
  const t0 = performance.now(), long = 1900;
  let last = t0;
  requestAnimationFrame(function step(t) {
    const dt = Math.min(0.05, (t - last) / 1000), left = 1 - (t - t0) / long;
    last = t;
    if (left <= 0) return c.remove();
    g.clearRect(0, 0, c.width, c.height);
    g.globalAlpha = Math.min(1, left * 2.5);
    for (const b of bits) { b.vx *= 0.975; b.vy = b.vy * 0.975 + 900 * far * dt; b.x += b.vx * dt; b.y += b.vy * dt; b.r += b.s * dt; g.save(); g.translate(b.x, b.y); g.rotate(b.r); g.scale(1, Math.cos(b.r * 2)); g.fillStyle = b.hue; g.fillRect(-b.w / 2, -b.w / 4, b.w, b.w / 2); g.restore(); }
    requestAnimationFrame(step);
  });
}
new MutationObserver((list) => {
  if (performance.now() - lastPress > 1500 || !some()) return;
  for (const m of list) {
    const b = m.target;
    if (m.oldValue !== "false" || b.getAttribute("aria-pressed") !== "true" || !b.matches(".like, #np-like, #bar-like") || !b.offsetWidth) continue;
    if (!full()) { run(b, [{ opacity: 0.4 }, { opacity: 1 }], 260); continue; }
    (HEARTS[look().heart] ?? HEARTS[""])(b);
  }
}).observe(document.body, { subtree: true, attributes: true, attributeFilter: ["aria-pressed"], attributeOldValue: true });
function sparks(b) {
    $$("svg", b).forEach((s) => run(s, [{ transform: "scale(1)" }, { transform: "scale(.6)", offset: 0.2 }, { transform: "scale(1.35)", offset: 0.55 }, { transform: "scale(1)" }], 480, { easing: EASE }));
    const burst = document.createElement("span");
    burst.className = "burst";
    burst.setAttribute("aria-hidden", "true");
    burst.innerHTML = "<i></i>".repeat(8);
    b.append(burst);
    setTimeout(() => burst.remove(), ms(700));
}

// ---------- covers lean toward the mouse ----------
if (matchMedia("(hover: hover) and (pointer: fine)").matches) {
  let on = null, frame = 0, last = null;
  const clear = () => { on?.classList.remove("tilting"); for (const v of ["--rx", "--ry", "--gx", "--gy"]) on?.style.removeProperty(v); on = null; };
  const draw = () => {
    frame = 0;
    const el = last.target.closest?.(".orb, .card .cover, .hero .cover");
    if (el !== on) { clear(); if (el && full() && lookSwitch("tilt")) on = el; }
    if (!on) return;
    const r = on.getBoundingClientRect(), x = (last.clientX - r.x) / r.width, y = (last.clientY - r.y) / r.height;
    on.classList.add("tilting");
    on.style.setProperty("--ry", `${((x - 0.5) * 12).toFixed(2)}deg`);
    on.style.setProperty("--rx", `${((0.5 - y) * 12).toFixed(2)}deg`);
    on.style.setProperty("--gx", `${(x * 100).toFixed(0)}%`);
    on.style.setProperty("--gy", `${(y * 100).toFixed(0)}%`);
  };
  document.addEventListener("pointermove", (e) => { last = e; frame ||= requestAnimationFrame(draw); }, { passive: true });
  document.documentElement.addEventListener("pointerleave", clear);
}

// ---------- pictures fade in the first time they load ----------
const seen = new Set();
document.addEventListener("load", (e) => {
  const img = e.target;
  if (img.tagName !== "IMG" || !img.closest(".cover, .row, .q-item, .card")) return;
  if (seen.has(img.src)) return;
  if (seen.size > 3000) seen.clear();
  seen.add(img.src);
  if (some()) run(img, [{ opacity: 0 }, { opacity: 1 }], 280, { easing: "ease-out" });
}, true);

// How loud the music is right now, 0 to 1, for what moves with it. Set only where it shows:
// on the whole page it would mean working out every style again many times a second.
let pulse = 0;
export const beats = () => full() && (root.dataset.beat ? root.dataset.beat === "on" : root.dataset.theme === "pulsar");
export function beat(energy) {
  const e = beats() ? Math.round(energy * 40) / 40 : 0;  // steps too small to see aren't drawn
  if (e === pulse) return;
  pulse = e;
  $("#orb").style.setProperty("--energy", e);
  $("#btn-play").style.setProperty("--energy", e);
}

export function init() {
  const main = $("#main");
  new MutationObserver(() => {
    // a playlist's own cover, for the blurred header
    const hero = $(".hero", main), pic = hero && $(".cover img", hero);
    if (pic && !hero.style.getPropertyValue("--hero-art")) hero.style.setProperty("--hero-art", `url(${JSON.stringify(pic.src)})`);
    if (!fresh || !main.firstElementChild || $(":scope > .skeleton, :scope > .page-loading", main)) return;
    fresh = false;
    enter(main);
  }).observe(main, { childList: true });
}
