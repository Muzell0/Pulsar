// Dressing up: a design by the time of day or for a playlist, seasonal effects, little sounds, the
// app's own icon, and a live look at a design before you switch. All of it is for this device.

import { post, preview } from "./api.js";
import { $, $$, esc, toast } from "./ui.js";
import * as store from "./store.js";
import { frames } from "./pace.js";
import { THEMES, autoRules, look, motion, savedThemes, setAuto, setLook, themeOf } from "./theme.js";

const read = (k, or = "") => { try { return localStorage.getItem(k) ?? or; } catch { return or; } };
const write = (k, v) => { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch {} };

// ---------- seasons ----------
const SEASONS = [["", "Off"], ["auto", "By the date"], ["snow", "Snow"], ["fireworks", "Fireworks"], ["halloween", "Halloween"], ["hearts", "Hearts"], ["petals", "Petals"], ["leaves", "Leaves"]];
/** What the date calls for. */
export function seasonOf(d = new Date()) {
  const n = (d.getMonth() + 1) * 100 + d.getDate();
  if (n === 1231 || n === 101 || n === 704) return "fireworks";
  if (n >= 1201 || n <= 106) return "snow";
  if (n >= 1018 && n <= 1031) return "halloween";
  if (n >= 212 && n <= 214) return "hearts";
  if (n >= 320 && n <= 420) return "petals";
  if (n >= 922 && n <= 1130) return "leaves";
  return "";
}
const DRAW = { snow: null, hearts: "❤", petals: "🌸", leaves: "🍂", halloween: ["🦇", "🎃", "👻"] };
let canvas = null, bits = [], endFall = null, season = "", last = 0;
export function dressUp() {
  const pick = read("pulsar.season");
  season = preview || motion() === "none" || !pick ? "" : pick === "auto" ? seasonOf() : pick;
  endFall?.();
  endFall = null;
  if (!season) { canvas?.remove(); canvas = null; bits = []; return; }
  if (!canvas) { canvas = Object.assign(document.createElement("canvas"), { className: "season", ariaHidden: "true" }); document.body.append(canvas); }
  size();
  const many = Math.min(70, Math.round((innerWidth * innerHeight) / 18000));
  bits = season === "fireworks" ? [] : Array.from({ length: season === "snow" ? many : Math.ceil(many / 4) }, () => bit(true));
  last = 0;
  endFall = frames(step, 30, { away: 5 });
}
const size = () => { if (canvas) { canvas.width = innerWidth; canvas.height = innerHeight; } };
addEventListener("resize", size);
const any = (a, b) => a + Math.random() * (b - a);
const bit = (spread) => {
  const what = DRAW[season], bat = Array.isArray(what);
  return { x: any(0, innerWidth), y: spread ? any(-20, innerHeight) : bat ? any(0, innerHeight) : -30, r: what ? any(12, 24) : any(1.2, 3.6), vy: bat ? any(-14, 10) : any(18, 52), vx: bat ? any(24, 70) * (Math.random() < 0.5 ? -1 : 1) : any(-10, 10), sway: any(0, 6), turn: any(-0.6, 0.6), a: any(0.35, 0.85), what: bat ? what[Math.floor(any(0, what.length))] : what };
};
function burst() {
  const x = any(0.12, 0.88) * canvas.width, y = any(0.1, 0.5) * canvas.height, hue = any(0, 360);
  for (let i = 0; i < 54; i++) { const t = (i / 54) * Math.PI * 2, v = any(60, 190); bits.push({ x, y, vx: Math.cos(t) * v, vy: Math.sin(t) * v, life: 1, hue: hue + any(-20, 20) }); }
}
function step(now) {
  const dt = Math.min(0.1, last ? (now - last) / 1000 : 0.03), g = canvas.getContext("2d"), light = document.documentElement.dataset.light !== undefined;
  last = now;
  g.clearRect(0, 0, canvas.width, canvas.height);
  if (season === "fireworks") {
    if (Math.random() < dt * 0.7 && bits.length < 260) burst();
    bits = bits.filter((b) => (b.life -= dt * 0.65) > 0);
    for (const b of bits) { b.x += b.vx * dt; b.y += b.vy * dt; b.vx *= 0.975; b.vy = b.vy * 0.975 + 42 * dt; g.globalAlpha = b.life * 0.9; g.fillStyle = `hsl(${b.hue} 95% ${light ? 45 : 66}%)`; g.beginPath(); g.arc(b.x, b.y, 2.1, 0, 7); g.fill(); }
    return;
  }
  for (let i = 0; i < bits.length; i++) {
    const b = bits[i];
    b.sway += dt;
    b.y += b.vy * dt; b.x += (b.vx + Math.sin(b.sway) * 12) * dt;
    if (b.y > canvas.height + 30 || b.y < -40 || b.x < -40 || b.x > canvas.width + 40) { bits[i] = bit(false); if (Array.isArray(DRAW[season])) bits[i].x = bits[i].vx > 0 ? -30 : canvas.width + 30; continue; }
    g.globalAlpha = b.a * (b.what ? 0.6 : 1);
    if (b.what) { g.save(); g.translate(b.x, b.y); g.rotate(Math.sin(b.sway * b.turn) * 0.7); g.font = `${b.r}px sans-serif`; g.fillStyle = "#ff5d8f"; g.fillText(b.what, 0, 0); g.restore(); }
    else { g.fillStyle = light ? "#9fb7d6" : "#fff"; g.beginPath(); g.arc(b.x, b.y, b.r, 0, 7); g.fill(); }
  }
}

// ---------- little sounds ----------
let audio = null, rest = 0, air = null;
const soundsOn = () => read("pulsar.sounds") === "1";
/** Short and quiet, made on the spot. */
export function blip(kind) {
  if (!soundsOn() || preview) return;
  try {
    audio ??= new (window.AudioContext || window.webkitAudioContext)();
    audio.resume();
    clearTimeout(rest);
    rest = setTimeout(() => audio.suspend(), 5000);  // silence costs something too while it runs
    const at = audio.currentTime, notes = { tap: [[520, 0, .03, .035]], play: [[392, 0, .07, .05], [587, .05, .1, .05]], pause: [[587, 0, .07, .05], [392, .05, .1, .05]], like: [[659, 0, .08, .05], [880, .07, .09, .05], [1175, .14, .16, .045]], on: [[660, 0, .05, .04]], off: [[440, 0, .05, .04]] }[kind];
    if (kind === "page") return whoosh(at);
    for (const [hz, when, long, loud] of notes) {
      const o = audio.createOscillator(), g = audio.createGain();
      o.type = "sine"; o.frequency.value = hz;
      g.gain.setValueAtTime(0, at + when); g.gain.linearRampToValueAtTime(loud, at + when + 0.006); g.gain.exponentialRampToValueAtTime(0.0001, at + when + long);
      o.connect(g).connect(audio.destination);
      o.start(at + when); o.stop(at + when + long + 0.02);
    }
  } catch {}
}
/** A breath of air as one page makes way for the next: noise, through a filter that opens and closes. */
function whoosh(at) {
  const long = 0.26, n = Math.ceil(audio.sampleRate * long);
  if (!air) { air = audio.createBuffer(1, n, audio.sampleRate); const d = air.getChannelData(0); for (let i = 0; i < n; i++) d[i] = Math.random() * 2 - 1; }
  const s = audio.createBufferSource(), f = audio.createBiquadFilter(), g = audio.createGain();
  s.buffer = air;
  f.type = "bandpass"; f.Q.value = 0.9;
  f.frequency.setValueAtTime(380, at); f.frequency.exponentialRampToValueAtTime(1500, at + long * 0.4); f.frequency.exponentialRampToValueAtTime(500, at + long);
  g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(0.028, at + long * 0.35); g.gain.linearRampToValueAtTime(0, at + long);
  s.connect(f).connect(g).connect(audio.destination);
  s.start(at);
}
addEventListener("hashchange", () => blip("page"));
document.addEventListener("click", (e) => {
  if (!soundsOn()) return;
  const b = e.target.closest?.("button, a, [role=button], input[type=checkbox]");
  if (!b) return;
  if (b.type === "checkbox") return blip(b.checked ? "on" : "off");
  const says = `${b.dataset.act ?? ""} ${b.getAttribute("aria-label") ?? ""}`;
  blip(/save to liked|like this/i.test(says) ? "like" : /^\s*pause/i.test(says) ? "pause" : /^\s*play\b/i.test(says) ? "play" : "tap");
}, true);

// ---------- the app's own icon ----------
const ICONS = ["", "spotify", "ytmusic", "soundcloud", "pandora", "applemusic", "tidal", "amazon", "deezer", "midnight"];
const iconName = () => { const p = read("pulsar.icon"); return p === "match" ? (ICONS.includes(look().theme) ? look().theme : "") : ICONS.includes(p) ? p : ""; };
const small = (id) => (id ? `icons/${id}/192.png` : "icons/icon-192.png");
let told = null;
export function wearIcon() {
  const id = iconName(), link = (rel) => $(`link[rel="${rel}"]`);
  if (id === told || preview) return;
  if (told === null && !id && !read("pulsar.icon.pc")) { told = id; return; }  // nothing was ever picked
  told = id;
  link("icon").href = id ? small(id) : "icon.svg";
  link("icon").type = id ? "image/png" : "image/svg+xml";
  link("apple-touch-icon").href = id ? `icons/${id}/512.png` : "icons/apple-touch-icon.png";
  const m = link("manifest"), u = new URL(m.href);
  id ? u.searchParams.set("icon", id) : u.searchParams.delete("icon");
  m.href = u;
  if (document.documentElement.hasAttribute("data-frameless") || window.pywebview) { write("pulsar.icon.pc", "1"); post("/api/pc/icon", { name: id }).catch(() => {}); }  // the app's window on this PC
}

// ---------- a live look before you switch ----------
let pop = null, wait = 0;
export function hidePreview() { clearTimeout(wait); pop?.remove(); pop = null; }
function showPreview(id, near) {
  hidePreview();
  const phone = matchMedia("(max-width: 720px)").matches, w = phone ? 390 : 1360, h = phone ? 760 : 800;
  const k = phone ? Math.min((innerWidth - 60) / w, (innerHeight - 190) / h) : 520 / w;
  pop = document.createElement("div");
  pop.className = `design-look${phone ? " center" : ""}`;
  pop.innerHTML = `<div class="design-frame" style="width:${w * k}px;height:${h * k}px"><iframe src="./?preview=${encodeURIComponent(id)}#/home" title="Preview of ${esc(themeOf(id).name)}" tabindex="-1" inert style="width:${w}px;height:${h}px;transform:scale(${k})"></iframe></div>
    ${phone ? `<div class="dialog-actions"><button class="ghost" data-close>Close</button><button class="pill" data-use>Use ${esc(themeOf(id).name)}</button></div>` : `<b>Your Home in ${esc(themeOf(id).name)}</b>`}`;
  $("iframe", pop).addEventListener("load", () => setTimeout(() => pop?.classList.add("ready"), 500));
  document.body.append(pop);
  if (!phone) {
    const z = Number(document.documentElement.style.zoom) || 1, r = near.getBoundingClientRect(), pw = pop.offsetWidth, ph = pop.offsetHeight, vw = innerWidth / z, vh = innerHeight / z;
    const right = r.right / z + 12 + pw < vw;
    pop.style.left = `${right ? r.right / z + 12 : Math.max(8, r.left / z - pw - 12)}px`;
    pop.style.top = `${Math.max(8, Math.min(vh - ph - 8, r.top / z + r.height / z / 2 - ph / 2))}px`;
  }
  pop.onclick = (e) => { if (e.target.closest("[data-use]")) { setLook({ theme: id, accent: "" }); toast(`This device now looks like ${themeOf(id).name}`); } if (e.target === pop || e.target.closest("button")) hidePreview(); };
}
/** Hovering anything in `box` that has a data-id shows that design. */
export function previews(box) {
  if (matchMedia("(hover: hover)").matches) {
    box.addEventListener("mouseover", (e) => {
      const c = e.target.closest("[data-id]");
      if (!c || c.contains(e.relatedTarget)) return;
      clearTimeout(wait);
      wait = setTimeout(() => c.isConnected && c.dataset.id !== look().theme && showPreview(c.dataset.id, c), 650);
    });
    box.addEventListener("mouseout", (e) => { const c = e.target.closest("[data-id]"); if (c && !c.contains(e.relatedTarget)) hidePreview(); });
  }
  box.addEventListener("click", (e) => { const b = e.target.closest("[data-preview]"); if (b) { e.stopImmediatePropagation(); showPreview(b.closest("[data-id]").dataset.id, b); } else hidePreview(); }, true);
}
addEventListener("hashchange", hidePreview);
addEventListener("blur", hidePreview);

// ---------- Settings > Customize ----------
const themes = () => [...THEMES, ...savedThemes().map((t) => ({ id: `mine:${t.id}`, name: t.name }))];
const options = (now) => themes().map((t) => `<option value="${esc(t.id)}"${t.id === now ? " selected" : ""}>${esc(t.name)}</option>`).join("");
export const settingsHTML = () => `<section class="block" id="c-auto"><h2>Designs that change by themselves</h2>
    <p>Light in the morning and dark at night, or one design for the gym playlist. This device only.</p><div data-auto></div></section>
  <section class="block" id="c-extras"><h2>Extras</h2>
    <p class="label">Seasons</p><p>Something falling over the page. By the date is snow in December, fireworks on New Year's and July 4th, bats before Halloween, hearts, petals and leaves.</p>
    <div class="chips flat">${SEASONS.map(([id, name]) => `<button class="chip" data-season="${id}" aria-pressed="${read("pulsar.season") === id}">${name}</button>`).join("")}</div>
    <label class="switch" style="margin-top:22px"><input type="checkbox" data-sounds${soundsOn() ? " checked" : ""}>Little sounds</label><p class="setting-sub">Soft clicks for buttons, and a chime when you like a song.</p>
    <p class="label">App icon</p>
    <div class="icon-row">${[["", "Pulsar"], ["match", "Match the design"], ...ICONS.slice(1).map((id) => [id, themeOf(id).name])].map(([id, name]) => `<button data-icon="${id}" aria-pressed="${read("pulsar.icon") === id}" title="${esc(name)}">${id === "match" ? `<span class="icon-match"><img src="${small("spotify")}" alt=""><img src="${small("soundcloud")}" alt=""><img src="${small("deezer")}" alt=""></span>` : `<img src="${small(id)}" alt="" loading="lazy">`}<small>${esc(name)}</small></button>`).join("")}</div>
    <p class="setting-sub">On your PC the window and its taskbar button change right away (a pinned shortcut keeps its own). On a phone, take Pulsar off your home screen and add it again: phones only look at the icon then.</p></section>`;

export async function wireSettings(main, alive, picked) {
  $$("[data-season]", main).forEach((b) => b.addEventListener("click", () => { write("pulsar.season", b.dataset.season); $$("[data-season]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); dressUp(); if (b.dataset.season === "auto" && !seasonOf()) toast("Nothing for today's date. It comes by itself when there is."); }));
  $("[data-sounds]", main).addEventListener("change", (e) => { write("pulsar.sounds", e.target.checked ? "1" : ""); if (e.target.checked) blip("like"); });
  $$("[data-icon]", main).forEach((b) => b.addEventListener("click", () => { write("pulsar.icon", b.dataset.icon); $$("[data-icon]", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); wearIcon(); if (matchMedia("(pointer: coarse)").matches) toast("Add Pulsar to your home screen again to see it there"); }));
  const box = $("[data-auto]", main), lists = (store.summary?.playlists ?? []);
  const name = (id) => lists.find((p) => p.id === id)?.name ?? "A playlist";
  const draw = () => {
    const r = autoRules();
    box.innerHTML = `${r.times.map((x, i) => `<div class="auto-row" data-time="${i}"><span>From</span><input type="time" value="${esc(x.from)}" required aria-label="From"><select aria-label="Design">${options(x.theme)}</select><button class="icon-btn" data-off aria-label="Remove"><svg><use href="#i-x"/></svg></button></div>`).join("")}
      ${Object.entries(r.playlists).map(([id, theme]) => `<div class="auto-row" data-list="${esc(id)}"><span>While <b>${esc(name(id))}</b> plays</span><select aria-label="Design">${options(theme)}</select><button class="icon-btn" data-off aria-label="Remove"><svg><use href="#i-x"/></svg></button></div>`).join("")}
      <div class="settings-row"><button class="ghost small" data-add-time>Add a time</button><label class="ghost small pick-list-label">Add a playlist<select data-add-list aria-label="Add a playlist"><option value="">Pick one</option>${lists.filter((p) => !(p.id in r.playlists)).map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label></div>
      ${r.times.length === 1 ? `<p class="setting-sub">Add a second time for when it should change back.</p>` : ""}`;
  };
  const save = (r) => { setAuto(r); draw(); picked(); };
  box.addEventListener("change", (e) => {
    const r = autoRules(), t = e.target.closest("[data-time]"), l = e.target.closest("[data-list]");
    if (e.target.matches("[data-add-list]")) { if (e.target.value) r.playlists[e.target.value] = look().theme; }
    else if (t) r.times[t.dataset.time] = { from: $("input", t).value || "00:00", theme: $("select", t).value };
    else if (l) r.playlists[l.dataset.list] = $("select", l).value;
    save(r);
  });
  box.addEventListener("click", (e) => {
    const r = autoRules(), row = e.target.closest("[data-off]")?.parentElement;
    if (e.target.closest("[data-add-time]")) { r.times.push(r.times.length ? { from: "20:00", theme: look().theme } : { from: "07:00", theme: look().theme }); save(r); }
    if (row) { row.dataset.list !== undefined ? delete r.playlists[row.dataset.list] : r.times.splice(Number(row.dataset.time), 1); save(r); }
  });
  draw();
}

window.addEventListener("pulsar:look", () => { wearIcon(); });
window.addEventListener("pulsar:theme", () => dressUp());
window.addEventListener("pulsar:gaming", () => dressUp());  // gone for a game, and back after it
if (!preview) { dressUp(); wearIcon(); setInterval(() => { if (read("pulsar.season") === "auto" && season !== seasonOf()) dressUp(); }, 600000); }
