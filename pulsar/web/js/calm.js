// Whole-screen moments: breathing with a shape, the nightstand clock, the wall of covers, and the countdown
// that lands a song's best second on midnight.

import { api, post } from "./api.js";
import * as store from "./store.js";
import * as wave from "./wave.js";
import { $, $$, art, artists, attempt, clock, coverHTML, esc, openDialog, toast } from "./ui.js";
import { confetti } from "./motion.js";
import { gaming, inFront } from "./pace.js";

let ctx;
export const init = (k) => { ctx = k; watchIdle(); api("/api/countdown").then((r) => onCountdown({ countdown: r.countdown })).catch(() => {}); };
const read = (k, or) => { try { return localStorage.getItem(k) ?? or; } catch { return or; } };
const write = (k, v) => { try { localStorage.setItem(k, v); } catch { /* private window */ } };

// ---------- something over the whole screen ----------
let over = null;
function cover(cls, label, html) {
  close();
  const el = Object.assign(document.createElement("div"), { className: `whole ${cls}`, innerHTML: html });
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-label", label);
  el.tabIndex = -1;
  document.body.append(el);
  over = { el, back: document.activeElement, stops: [], awake: null };
  const mine = over, stay = async () => { if (document.visibilityState === "visible" && over === mine) mine.awake = await navigator.wakeLock?.request("screen").catch(() => null) ?? null; };
  stay();
  document.addEventListener("visibilitychange", stay);
  mine.stops.push(() => document.removeEventListener("visibilitychange", stay));
  el.addEventListener("click", (e) => { if (e.target.closest("[data-whole-close]")) close(); });
  el.focus();
  return mine;
}
export function close() {
  if (!over) return false;
  const was = over;
  over = null;
  was.stops.forEach((f) => f());
  was.awake?.release?.();
  was.el.remove();
  was.back?.focus?.();
  return true;
}
document.addEventListener("keydown", (e) => { if (over && e.key === "Escape") { e.stopPropagation(); close(); } }, true);
const CLOSE = `<button class="icon-btn whole-x" data-whole-close aria-label="Close"><svg><use href="#i-x"/></svg></button>`;
const timer = (o, fn, ms) => { const t = setInterval(fn, ms); o.stops.push(() => clearInterval(t)); return t; };
const now12 = (d = new Date()) => d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });

// ---------- breathing ----------
export const PATTERNS = {
  calm: ["Calm", "In for 4, out for 6", [["Breathe in", 4], ["Breathe out", 6]]],
  box: ["Box", "In, hold, out, hold, 4 each", [["Breathe in", 4], ["Hold", 4], ["Breathe out", 4], ["Hold", 4]]],
  sleep: ["Sleep", "In for 4, hold 7, out for 8", [["Breathe in", 4], ["Hold", 7], ["Breathe out", 8]]],
};
export function breathe(main) {
  let kind = "calm", mins = 3, music = true;
  const draw = () => {
    main.innerHTML = `<div class="page guess"><h1 class="page-title">Breathing</h1><p class="lede">A few quiet minutes with a shape to breathe with.</p>
      <div class="breathe-kinds">${Object.entries(PATTERNS).map(([k, [name, says]]) => `<button data-kind="${k}" aria-pressed="${k === kind}"><b>${name}</b><small>${says}</small></button>`).join("")}</div>
      <div class="chips flat centered">${[1, 3, 5, 10].map((m) => `<button class="chip" data-mins="${m}" aria-pressed="${m === mins}">${m} min</button>`).join("")}</div>
      <label class="switch"><input type="checkbox"${music ? " checked" : ""}>Play my calmest songs</label><p><button class="pill" data-go>Start</button></p></div>`;
    main.onclick = (e) => {
      const b = e.target.closest("button");
      if (b?.dataset.kind) { kind = b.dataset.kind; draw(); }
      if (b?.dataset.mins) { mins = Number(b.dataset.mins); draw(); }
      if (b?.dataset.go !== undefined) go();
    };
    $("input", main).onchange = (e) => { music = e.target.checked; };
  };
  const go = async () => {
    const [, , parts] = PATTERNS[kind], o = cover("breathe", "Breathing", `${CLOSE}<div class="breath"><i></i><i></i><i></i><b aria-live="polite"></b></div><p></p>`);
    if (music) api("/api/sound/mood?x=0.5&y=0.02&count=30").then(({ tracks }) => tracks.length && over === o && ctx.play(tracks, 0, { source: null, shuffle: false })).catch(() => {});
    const shape = $(".breath", o.el), word = $("b", shape), left = $("p", o.el), until = performance.now() + mins * 60000;
    let i = -1, big = false, next = 0;
    word.textContent = "Get comfortable";
    const wait = performance.now() + 2500;
    timer(o, () => {
      const t = performance.now();
      left.textContent = clock(Math.max(0, (until - t) / 1000));
      if (t < wait || t < next) return;
      if (t >= until && !big) {  // always end on a breath out
        word.textContent = "Well done";
        left.textContent = "";
        return setTimeout(() => over === o && close(), 3000);
      }
      i = (i + 1) % parts.length;
      const [says, secs] = parts[i];
      next = t + secs * 1000;
      if (says === "Breathe in") big = true;
      if (says === "Breathe out") big = false;
      word.textContent = says;
      shape.style.setProperty("--long", `${secs}s`);
      shape.classList.toggle("big", big);
    }, 100);
  };
  draw();
}

// ---------- nightstand ----------
export async function nightstand() {
  const o = cover("nightstand", "Nightstand", `<div class="ns"><time></time><p class="ns-day"></p><p class="ns-alarm"></p><div class="ns-song" hidden><img alt=""><span><b></b><small></small></span>
    <button class="icon-btn" data-ctl="play" aria-label="Play or pause"><svg><use href="#i-play"/></svg></button></div></div><div class="ns-more">${CLOSE}<a href="#/settings/playback" data-whole-close>Change the alarm</a></div>`);
  const move = $(".ns", o.el);
  const draw = () => {
    const d = new Date(), t = ctx.current(), s = ctx.state?.();
    $("time", o.el).textContent = now12(d).replace(/\s?[AP]M$/i, "");
    $(".ns-day", o.el).textContent = d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
    move.style.translate = `${Math.sin(d / 4e5) * 14}px ${Math.cos(d / 5.3e5) * 18}px`;  // so the clock never burns into the screen
    const song = $(".ns-song", o.el);
    song.hidden = !t;
    if (t) { $("img", song).src = t.cover ? art(t.cover) : ""; $("img", song).hidden = !t.cover; $("b", song).textContent = t.title; $("small", song).textContent = artists(t); $("use", song).setAttribute("href", s?.playing ? "#i-pause" : "#i-play"); }
  };
  timer(o, draw, 1000);
  draw();
  const says = async () => { const a = await api("/api/alarm").catch(() => null), when = a?.again_at ?? a?.next; if (over === o) $(".ns-alarm", o.el).textContent = when ? `Alarm ${new Date(when).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" })}` : "No alarm set"; };
  says();
  timer(o, says, 60000);
  let bright;
  o.el.addEventListener("pointerdown", () => { o.el.classList.add("awake"); clearTimeout(bright); bright = setTimeout(() => o.el.classList.remove("awake"), 6000); });
}

// ---------- the wall of covers ----------
export async function wall() {
  const { tracks } = await api("/api/likes").catch(() => ({ tracks: [] }));
  const byCover = [...new Map(tracks.filter((t) => t.cover && t.id).map((t) => [t.cover, t])).values()].sort(() => Math.random() - 0.5);
  if (byCover.length < 12) return toast("Like a few more songs first. The wall is made of their covers.");
  const rows = Math.max(3, Math.round(innerHeight / 210)), each = Math.ceil(innerWidth / (innerHeight / rows)) + 2;
  const o = cover("covers-wall", "Your covers", `${CLOSE}<div class="cw">${Array.from({ length: rows }, (_, r) => { const list = Array.from({ length: each }, (_, i) => (r * each + i) % byCover.length), one = list.map((i) => `<button data-w="${i}" aria-label="Play ${esc(byCover[i].title)}">${coverHTML(byCover[i].cover)}<span><b>${esc(byCover[i].title)}</b><small>${esc(artists(byCover[i]))}</small></span></button>`).join(""); return `<div class="cw-row" style="--n:${each};--t:${(90 + r * 17).toFixed(0)}s;--dir:${r % 2 ? "reverse" : "normal"}"><div>${one}</div><div aria-hidden="true">${one.replaceAll("<button", '<button tabindex="-1"')}</div></div>`; }).join("")}</div><p class="cw-time"></p>`);
  o.el.style.setProperty("--rows", rows);
  const draw = () => { const t = ctx.current(), s = ctx.state?.(); $(".cw-time", o.el).innerHTML = `<b>${esc(now12())}</b>${t && s?.playing ? `<span>${esc(t.title)}<small>${esc(artists(t))}</small></span>` : ""}`; };
  draw();
  timer(o, draw, 2000);
  o.el.addEventListener("click", (e) => {
    const b = e.target.closest("[data-w]");
    if (!b) return;
    const i = Number(b.dataset.w);
    ctx.play([byCover[i], ...byCover.filter((_, k) => k !== i).slice(0, 60)], 0, { source: null, shuffle: false });
    setTimeout(draw, 700);
  });
}
const IDLE = "pulsar.saver.idle";
export const idleMinutes = () => Number(read(IDLE, "0")) || 0;
export const setIdle = (m) => write(IDLE, String(m));
const BIG = "pulsar.big.after";
/** Seconds without a touch before the song that's playing fills Pulsar. 0: never. */
export const bigAfter = () => Number(read(BIG, "0")) || 0;
export const setBig = (s) => write(BIG, String(s));
const WATCHING = /^#\/(lyrics|player)/;  // already about the song, or you're reading along
function bigCover(quiet) {
  const s = bigAfter();
  if (!s || quiet < s * 1000 || !ctx.state?.()?.playing || !ctx.current?.() || over || gaming() || document.hidden || WATCHING.test(location.hash)) return;
  if (document.querySelector("dialog[open], .menu:not([hidden]), .car:not([hidden]), .stage:not([hidden])") || $("#np-video")?.checkVisibility?.()) return;
  ctx.big();
}
function watchIdle() {
  let last = Date.now(), touched = last;  // the wall also starts over while you're in another window
  for (const ev of ["pointermove", "pointerdown", "keydown", "wheel", "touchstart"]) addEventListener(ev, () => { last = touched = Date.now(); }, { passive: true, capture: true });
  setInterval(() => bigCover(Date.now() - touched), 5000);
  setInterval(() => {
    const m = idleMinutes();
    if (!inFront() || gaming()) { last = Date.now(); return; }  // you're busy in another window, not gone
    if (!m || over || document.hidden || document.fullscreenElement || document.querySelector("dialog[open], .car:not([hidden]), .stage:not([hidden], .docked)") || Date.now() - last < m * 60000) return;
    last = Date.now();
    wall();
  }, 15000);
}

// ---------- the midnight countdown ----------
/** Where the drop is: the biggest step up from quiet to loud, in seconds. peaks: the song's waveform. */
export function drop(peaks, length) {
  if (!peaks?.length || !length) return null;
  const w = Math.max(2, Math.round((5 / length) * peaks.length)), sum = [0];
  for (const p of peaks) sum.push(sum.at(-1) + p);
  let best = 0, at = null;
  for (let i = w; i < peaks.length - w; i++) { const up = (sum[i + w] - sum[i]) - (sum[i] - sum[i - w]); if (up > best) { best = up; at = i; } }
  return at === null ? null : (at / peaks.length) * length;
}
const midnight = () => { const d = new Date(); d.setHours(24, 0, 0, 0); return d; };
const forInput = (d) => new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
export async function countdownDialog(t = ctx.current()) {
  const { countdown: set } = await api("/api/countdown").catch(() => ({}));
  if (set) t = set.track;
  if (!t) return toast("Play the song first, then open this again");
  const d = openDialog("countdown-dialog", "sift-dialog"), len = t.duration || 240;
  d.innerHTML = `<form method="dialog"><h2>Midnight countdown</h2><p class="page-sub">Pulsar starts the song so your moment lands at exactly the time you pick.</p>
    <div class="cd-song">${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></span></div>
    <label class="field">The moment<input type="range" name="moment" min="0" max="${Math.floor(len)}" step="0.1" value="${set?.moment ?? Math.min(60, len / 3)}"></label>
    <div class="cd-line"><b class="cd-at"></b><button type="button" class="ghost small" data-find>Find the drop</button><button type="button" class="ghost small" data-now>Where it is now</button><button type="button" class="ghost small" data-try>Hear it</button></div>
    <label class="field">Lands at<input type="datetime-local" name="at" value="${forInput(set ? new Date(set.at * 1000) : midnight())}"></label>
    <p class="fine">Keep Pulsar open on the device that plays it, with the volume up. Another countdown replaces this one.</p>
    <div class="dialog-actions">${set ? `<button type="button" class="ghost" data-off>Turn it off</button>` : ""}<button type="button" class="ghost" data-close>Cancel</button><button class="pill">${set ? "Save" : "Set it"}</button></div></form>`;
  const m = $("[name=moment]", d), draw = () => { $(".cd-at", d).textContent = `${clock(Number(m.value))}.${Math.floor((m.value % 1) * 10)}`; m.style.setProperty("--fill", `${(m.value / m.max) * 100}%`); };
  m.oninput = draw;
  draw();
  const same = () => ctx.current()?.id === t.id;
  $("[data-now]", d).hidden = !same();
  $("[data-now]", d).onclick = () => { m.value = ctx.position(); draw(); };
  $("[data-try]", d).onclick = () => { const at = Math.max(0, m.value - 4); same() ? attempt(() => post("/api/player/seek", { value: at })) : ctx.play([t], 0, { source: null, at }); toast("It lands 4 seconds from here"); };
  $("[data-find]", d).onclick = async (e) => {
    e.target.disabled = true;
    const at = drop(await wave.load(t.id, () => d.open), len);
    e.target.disabled = false;
    if (at === null) return toast("Pulsar hasn't heard this song yet. Play it once, then try again.");
    m.value = at; draw();
  };
  $("[data-close]", d).onclick = () => d.close();
  $("[data-off]", d)?.addEventListener("click", async () => { if (await attempt(() => api("/api/countdown", { method: "DELETE" }))) { d.close(); toast("Countdown off"); } });
  $("form", d).onsubmit = async (e) => {
    e.preventDefault();
    const at = new Date($("[name=at]", d).value);
    if (await attempt(() => api("/api/countdown", { method: "PUT", body: { track: { ...store.clean(t) }, moment: Number(m.value), at: at / 1000 } }))) { d.close(); toast(`Set. ${t.title} hits at ${now12(at)}.`); }
  };
  d.showModal();
}
let counting = 0;
export function onCountdown(msg) {
  clearInterval(counting);
  if (msg.now) { $(".count")?.remove(); return confetti(140); }
  const c = msg.countdown;
  if (msg.missed) toast("The countdown's moment passed while this PC was asleep", { seen: true });
  if (!c) return $(".count")?.remove();
  const off = Date.now() / 1000 - c.now;  // this device's clock can be a little off from the PC's
  counting = setInterval(() => {
    const left = c.at - (Date.now() / 1000 - off);
    if (left > 10 || document.hidden) return;
    let el = $(".count");
    if (left <= 0) { el?.remove(); return clearInterval(counting); }
    if (!el) { el = Object.assign(document.createElement("div"), { className: "count" }); el.setAttribute("aria-hidden", "true"); document.body.append(el); }
    const n = String(Math.ceil(left));
    if (el.textContent !== n) { el.replaceChildren(Object.assign(document.createElement("b"), { textContent: n })); }
  }, 60);
}
