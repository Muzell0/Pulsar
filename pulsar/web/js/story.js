// Your listening told three ways: when you play what, the phases you went through, and any year as a
// full-screen story. Plus the map of artists to wander.

import { api } from "./api.js";
import * as store from "./store.js";
import { $, $$, art, artists, attempt, coverHTML, cssUrl, esc, plural, toast } from "./ui.js";
import { picture, rowsHTML, save, showPicture, wire } from "./past.js";
import { readable } from "./tint.js";

let ctx;
export const init = (k) => { ctx = k.ctx; };
const n = (x) => Number(x).toLocaleString();
const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "off";
const DAYS = Array.from({ length: 7 }, (_, i) => new Date(2024, 0, 1 + i));  // a Monday first
const dayName = (i, how = "long") => DAYS[i].toLocaleDateString(undefined, { weekday: how });
export const hourName = (h) => new Date(2024, 0, 1, h).toLocaleTimeString(undefined, { hour: "numeric" });

// ---------- when you play what ----------
const SPANS = [[0, "All of it"], [365, "Last year"], [90, "3 months"], [30, "30 days"]];
const MOODS = { happy: "Loud and happy", dark: "Loud and dark", warm: "Calm and warm", quiet: "Calm and sad" };
let byMood = false;  // the clock in colors of mood, not of how much
const PARTS = [["morning", "Mornings", "i-stage"], ["afternoon", "Afternoons"], ["evening", "Evenings"], ["night", "Late nights"]];

export async function when(main, arg, alive) {
  const days = SPANS.some(([d]) => String(d) === arg) ? Number(arg) : 0;
  const d = await api(`/api/past/when?days=${days}`);
  if (!alive()) return;
  const most = Math.max(1, ...d.grid), peak = d.grid.indexOf(most);
  const level = (x) => (x ? Math.min(4, 1 + Math.floor((x / most) ** 0.7 * 3.999)) : 0);
  const some = d.moods.some(Boolean);
  const cell = (x, i) => { const w = `${dayName(Math.floor(i / 24))} ${hourName(i % 24)}: ${x ? plural(x, "play") : "nothing"}${d.moods[i] ? `, ${MOODS[d.moods[i]].toLowerCase()}` : ""}`; return x ? `<button data-cell="${i}" data-level="${level(x)}" data-mood="${d.moods[i] ?? ""}" title="${esc(w)}" aria-label="${esc(w)}"></button>` : `<i data-level="0"></i>`; };
  const part = (k) => { const p = d.parts[k]; return p.plays ? `${p.artists.map(([a]) => `<b>${esc(a)}</b>`).join(", ")}${p.mood ? `<small class="mood-word"><i data-mood="${p.mood}"></i>${MOODS[p.mood]}</small>` : ""}` : "<small>Quiet</small>"; };
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/look">Look back</a><h1 class="page-title">When you play what</h1>
    <div class="chips flat">${SPANS.map(([x, w]) => `<a class="chip" href="#/when/${x}" ${x === days ? 'aria-current="page"' : ""}>${w}</a>`).join("")}</div>
    ${d.plays ? `<p class="lede">You play the most on ${dayName(Math.floor(peak / 24))}s around ${hourName(peak % 24)}. Tap an hour to hear it.</p>
      <div class="chips flat" role="group" aria-label="What the colors show"><button class="chip" data-show="much" aria-pressed="${!byMood}">How much</button><button class="chip" data-show="mood" aria-pressed="${byMood}">What mood</button></div>
      <div class="mood-key"${byMood ? "" : " hidden"}>${some ? `${Object.entries(MOODS).map(([k, w]) => `<span><i data-mood="${k}"></i>${w}</span>`).join("")}<p class="fine">Next to what you usually play. Gray hours have too few songs Pulsar has listened to.</p>` : `<p class="page-sub">Pulsar hasn't listened to enough of these songs to know their mood. <a href="#/mood"><b>Let it listen to your songs</b></a>.</p>`}</div>
      <div class="clock-grid${byMood ? " moods" : ""}">${`<span></span>${Array.from({ length: 24 }, (_, h) => `<span class="hour">${h % 6 ? "" : hourName(h)}</span>`).join("")}`}
        ${DAYS.map((_, w) => `<span class="day">${dayName(w, "short")}</span>${d.grid.slice(w * 24, w * 24 + 24).map((x, h) => cell(x, w * 24 + h)).join("")}`).join("")}</div>
      <div data-hour></div>
      <h2 class="shelf-title">The sound of your day</h2>
      <table class="day-parts"><thead><tr><td></td><th scope="col">Weekdays</th><th scope="col">Weekends</th></tr></thead><tbody>${PARTS.map(([k, w]) => `<tr><th scope="row">${w}</th><td>${part(`week-${k}`)}</td><td>${part(`weekend-${k}`)}</td></tr>`).join("")}</tbody></table>`
    : `<p class="empty">No music on record for that stretch.</p>`}</div>`;
  $$("[data-show]", main).forEach((b) => b.addEventListener("click", () => {
    byMood = b.dataset.show === "mood";
    $$("[data-show]", main).forEach((x) => x.setAttribute("aria-pressed", String((x.dataset.show === "mood") === byMood)));
    $(".mood-key", main).hidden = !byMood;
    $(".clock-grid", main).classList.toggle("moods", byMood);
  }));
  $(".clock-grid", main)?.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-cell]");
    if (!b) return;
    $$(".clock-grid [aria-pressed]", main).forEach((x) => x.removeAttribute("aria-pressed"));
    b.setAttribute("aria-pressed", "true");
    const i = Number(b.dataset.cell), r = await attempt(() => api(`/api/past/when/${i}?days=${days}`));
    if (!r || !alive()) return;
    const box = document.createElement("div");  // a fresh one each time, so old clicks don't pile up
    box.innerHTML = `<h3>${dayName(Math.floor(i / 24))}, ${hourName(i % 24)}<small>${plural(r.plays, "play")}, mostly ${esc(r.artists.slice(0, 2).map(([a]) => a).join(" and "))}${d.moods[i] ? `. ${MOODS[d.moods[i]]}` : ""}</small></h3>${rowsHTML("h", r.tracks.slice(0, 8), (t) => plural(t.plays, "play"))}`;
    wire(box, { h: r.tracks });
    $("[data-hour]", main).replaceChildren(box);
  });
}

// ---------- eras ----------
const monthYear = (s) => new Date(s * 1000).toLocaleDateString(undefined, { month: "long", year: "numeric" });
const span = (e) => { const a = monthYear(e.start), b = monthYear(e.end); return a === b ? a : `${a} to ${b}`; };
/** A name for a phase: who it was about. */
export const eraName = (e) => (e.one ? `The ${e.artists[0][0].replace(/^the /i, "")} era` : e.artists.length > 1 ? `${e.artists[0][0]} and ${e.artists[1][0]}` : `Mostly ${e.artists[0][0]}`);

export async function eras(main, _, alive) {
  const { eras: list } = await api("/api/past/eras");
  if (!alive()) return;
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/look">Look back</a><h1 class="page-title">Your eras</h1>
    ${list.length ? `<p class="lede">Stretches where you kept coming back to the same people, found from ${plural(list.reduce((s, e) => s + e.plays, 0), "play")}.</p>
      <ol class="eras">${list.map((e, i) => `<li><div class="era-cover">${coverHTML([...new Set(e.tracks.map((t) => t.cover).filter(Boolean))].slice(0, 4))}</div><div class="era-body">
        <small>${esc(span(e))}</small><h2>${esc(eraName(e))}</h2>
        <div class="era-bar" aria-hidden="true">${e.artists.map(([, s]) => `<i style="flex:${s}"></i>`).join("")}<i class="rest" style="flex:${Math.max(0.02, 1 - e.artists.reduce((s, x) => s + x[1], 0))}"></i></div>
        <p>${e.artists.map(([a, s]) => `<b>${esc(a)}</b> ${Math.round(s * 100)}%`).join(", ")}. ${plural(e.plays, "play")}, about ${plural(Math.max(1, Math.round(e.minutes / 60)), "hour")}.</p>
        <div class="marks-act"><button class="pill small" data-play="${i}">Play it</button><button class="ghost small" data-keep="${i}">Save as a playlist</button></div></div></li>`).join("")}</ol>`
    : `<p class="empty">Not enough months of music yet. Bring your older plays with <a href="#/import"><b>your Spotify history</b></a> and your eras show up here.</p>`}</div>`;
  list.forEach((e) => store.absorb(e.tracks));
  $(".eras", main)?.addEventListener("click", (e) => {
    const p = e.target.closest("[data-play]"), k = e.target.closest("[data-keep]");
    if (p) ctx.play(list[p.dataset.play].tracks, 0);
    if (k) save(`${eraName(list[k.dataset.keep])}, ${span(list[k.dataset.keep])}`, list[k.dataset.keep].tracks);
  });
}

// ---------- a year as a story ----------
const LONG = 7000;  // how long a page stays
const nice = (iso) => new Date(`${iso}T12:00`).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });

function pages(w) {
  const songs = w.top_songs, months = Math.max(1, ...w.months), hours = Math.max(1, ...w.hours), days = w.minutes / 1440, peak = w.hours.indexOf(hours);
  const wall = songs.map((t) => coverHTML(t.cover));
  return [
    ["open", `<div class="w-wall" aria-hidden="true">${[...wall, ...wall, ...wall].slice(0, 12).join("")}</div><p>Your year in music</p><h2 class="w-year">${w.year}</h2>`, `${w.year}, your year in music`],
    ["time", `<p>You listened for</p><h2 class="w-huge" data-count="${w.minutes}">${n(w.minutes)}</h2><p>minutes. ${days >= 1 ? `That's ${days >= 10 ? Math.round(days) : days.toFixed(1)} days without a break.` : `That's ${(w.minutes / 60).toFixed(1)} hours.`}</p>
      <div class="w-months">${w.months.map((m, i) => `<i style="--h:${m / months};--i:${i}"><span>${new Date(2024, i, 1).toLocaleDateString(undefined, { month: "narrow" })}</span></i>`).join("")}</div>`, `${n(w.minutes)} minutes of music in ${w.year}`],
    ["song", `<p>One song stayed on top</p><div class="w-cover">${wall[0]}</div><h2>${esc(songs[0].title)}</h2><p>${esc(artists(songs[0]))}</p><p class="w-small">${plural(songs[0].plays, "play")}</p>`, `${songs[0].title} by ${artists(songs[0])}, ${plural(songs[0].plays, "play")}`],
    ["songs", `<p>Your top songs</p><ol>${songs.map((t, i) => `<li style="--i:${i}"><b>${i + 1}</b>${wall[i]}<span><strong>${esc(t.title)}</strong><small>${esc(artists(t))}</small></span></li>`).join("")}</ol>`, `Top songs: ${songs.map((t) => t.title).join(", ")}`],
    ["names", `<p>${plural(w.artists, "artist")} played for you. Mostly these.</p><ol>${w.top_artists.map(([a, , m], i) => `<li style="--i:${i};--s:${(1 - i * 0.14).toFixed(2)}">${esc(a)}<small>${plural(m, "minute")}</small></li>`).join("")}</ol>`, `Top artists: ${w.top_artists.map(([a]) => a).join(", ")}`],
    ["day", `<p>Your biggest day</p><h2>${esc(nice(w.big_day[0]))}</h2><p>${plural(w.big_day[1], "minute")} of music in one day.${w.streak > 2 ? ` And at your best, ${w.streak} days in a row without missing one.` : ""}</p>`, `Biggest day: ${nice(w.big_day[0])}, ${plural(w.big_day[1], "minute")}`],
    ["clock", `<p>Your hour</p><div class="w-dial" aria-hidden="true">${w.hours.map((h, i) => `<i style="--a:${i * 15}deg;--h:${h / hours}"${i === peak ? ' class="peak"' : ""}></i>`).join("")}<h2>${esc(hourName(peak))}</h2></div><p>More music played then than at any other time.</p>`, `Most music at ${hourName(peak)}`],
    ...(w.find ? [["find", `<p>${plural(w.new_songs, "song")} you'd never played before</p><div class="w-cover">${coverHTML(w.find.cover)}</div><h2>${esc(w.find.title)}</h2><p>by ${esc(artists(w.find))} is the one that stuck.</p>`, `Best find: ${w.find.title} by ${artists(w.find)}`]] : []),
    ["kind", `<p>That makes you</p><h2 class="w-title">${esc(w.kind)}</h2><p>${esc(w.why)}</p>`, `${w.kind}. ${w.why}`],
    ["end", `<h2>${w.year}</h2><dl><div><dt>Minutes</dt><dd>${n(w.minutes)}</dd></div><div><dt>Songs</dt><dd>${n(w.songs)}</dd></div><div><dt>Artists</dt><dd>${n(w.artists)}</dd></div><div><dt>Days with music</dt><dd>${n(w.days)}</dd></div></dl>
      <div class="w-acts"><button class="pill" data-pic>Make a picture</button><button class="ghost" data-play>Play your top songs</button><button class="ghost" data-again>Watch again</button></div>`, `${w.year} in music`],
  ];
}

/** The page behind #/wrapped: pick a year, and the story opens on top. */
export async function wrapped(main, arg, alive) {
  const { stories: years, plays } = await api("/api/past/look");
  if (!alive()) return;
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/look">Look back</a><h1 class="page-title">Pulsar Wrapped</h1>
    <p class="lede">${years.length ? "Your year as a story, any day you want it. This year's keeps growing." : plays ? "There isn't enough music in any year for a story yet. Keep playing, or bring your history from another app." : "Play some music first, or bring your history from another app. Then every year has its own story."}</p>
    <div class="w-years">${years.map((y) => `<a href="#/wrapped/${y}">${y}</a>`).join("")}</div></div>`;
  if (!/^\d{4}$/.test(arg)) return;
  const w = await attempt(() => api(`/api/past/wrapped/${arg}`));
  if (w && alive()) tell(w, () => { if (location.hash === `#/wrapped/${arg}`) history.replaceState(null, "", "#/wrapped"); });
}

export function tell(w, closed) {
  const list = pages(w), box = Object.assign(document.createElement("dialog"), { className: "wrapped" });
  let i = 0, started = 0, left = LONG, timer, held = false;
  const quiet = still();
  store.absorb(w.top_songs);
  box.setAttribute("aria-label", `Your ${w.year} in music`);
  box.innerHTML = `<div class="w-back" aria-hidden="true"></div><div class="w-bars" aria-hidden="true">${list.map(() => "<i><b></b></i>").join("")}</div>
    <div class="w-top"><span>Pulsar</span><button class="icon-btn" data-share aria-label="Make a picture of this page"><svg><use href="#i-share"/></svg></button><button class="icon-btn" data-x aria-label="Close"><svg><use href="#i-x"/></svg></button></div>
    <section class="w-page" aria-live="polite"></section>
    <button class="w-go back" aria-label="Back"></button><button class="w-go on" aria-label="Next"></button>`;
  document.body.append(box);
  const stage = $(".w-page", box), bars = $$(".w-bars b", box);
  const cover = w.top_songs.find((t) => t.cover)?.cover;
  if (cover) $(".w-back", box).style.backgroundImage = cssUrl(cover);
  const run = (ms) => {
    clearTimeout(timer);
    left = ms; started = performance.now();
    if (quiet || i === list.length - 1) return;
    timer = setTimeout(() => show(i + 1), ms);
  };
  const show = (to) => {
    if (to < 0 || to >= list.length) return;
    i = to;
    const [kind, html] = list[i];
    stage.className = `w-page w-${kind}`;
    stage.innerHTML = html;
    box.dataset.page = String(i % 5);
    bars.forEach((b, k) => { b.getAnimations?.().forEach((a) => a.cancel()); b.style.width = k < i || (k === i && (quiet || i === list.length - 1)) ? "100%" : "0"; });
    if (!quiet && i < list.length - 1) bars[i].animate([{ width: "0" }, { width: "100%" }], { duration: LONG, fill: "forwards" });
    const big = $("[data-count]", stage);
    if (big && !quiet) {
      const end = Number(big.dataset.count), t0 = performance.now();
      const step = (t) => { const p = Math.min(1, (t - t0) / 1600); big.textContent = n(Math.round(end * (1 - (1 - p) ** 4))); if (p < 1 && big.isConnected) requestAnimationFrame(step); };
      requestAnimationFrame(step);
    }
    run(LONG);
  };
  const hold = (on) => {
    if (on === held || quiet) return;
    held = on;
    bars[i].getAnimations?.().forEach((a) => (on ? a.pause() : a.play()));
    if (on) { clearTimeout(timer); left -= performance.now() - started; } else run(Math.max(200, left));
  };
  let down = 0;
  box.addEventListener("pointerdown", (e) => { down = performance.now(); if (e.target.closest(".w-go")) hold(true); });
  addEventListener("pointerup", box.up = () => hold(false));
  box.addEventListener("click", (e) => {
    if (e.target.closest("[data-x]")) return box.close();
    if (e.target.closest("[data-share]")) { hold(true); return pagePicture(w, list[i][2], list[i][0]); }
    if (e.target.closest("[data-pic]")) return picture({ title: `My ${w.year} in music`, big: n(w.minutes), unit: "minutes of music", songs: w.top_songs, names: w.top_artists.map(([a]) => a) });
    if (e.target.closest("[data-play]")) { ctx.play(w.top_songs, 0, { source: null }, `Your top songs of ${w.year}`); return; }
    if (e.target.closest("[data-again]")) return show(0);
    if (performance.now() - down > 400) return;  // that was a hold, not a tap
    if (e.target.closest(".back")) show(i - 1);
    if (e.target.closest(".on")) show(i + 1);
  });
  box.addEventListener("keydown", (e) => {
    if (e.key === "ArrowRight" || (e.key === " " && !e.target.closest("[data-pic],[data-play],[data-again],[data-share],[data-x]"))) { e.preventDefault(); e.stopPropagation(); show(i + 1); }
    if (e.key === "ArrowLeft") { e.preventDefault(); e.stopPropagation(); show(i - 1); }
  });
  box.addEventListener("close", () => { clearTimeout(timer); removeEventListener("pointerup", box.up); box.remove(); closed?.(); }, { once: true });
  box.showModal();
  $(".on", box).focus({ preventScroll: true });
  show(0);
}

/** One page of the story as a picture to send. */
async function pagePicture(w, says, kind) {
  const W = 1080, H = 1920, c = Object.assign(document.createElement("canvas"), { width: W, height: H }), g = c.getContext("2d");
  const css = getComputedStyle(document.documentElement), v = (k, or) => css.getPropertyValue(k).trim() || or, body = v("--body", "sans-serif"), head = v("--display", body);
  const t = kind === "find" ? w.find : w.top_songs[0];
  const img = await new Promise((done) => { const i = new Image(); i.onload = () => done(i); i.onerror = () => done(null); t?.cover ? (i.src = art(readable(t.cover))) : done(null); });
  g.fillStyle = "#0b0b0f"; g.fillRect(0, 0, W, H);
  if (img) { g.filter = "blur(110px) saturate(1.6)"; g.globalAlpha = 0.7; g.drawImage(img, -300, -100, W + 600, H + 200); g.filter = "none"; g.globalAlpha = 1; }
  else { const glow = g.createRadialGradient(W, 0, 0, W, 0, 1700); glow.addColorStop(0, v("--beam", "#1ed760")); glow.addColorStop(1, "#0b0b0f"); g.fillStyle = glow; g.fillRect(0, 0, W, H); }
  g.fillStyle = "rgba(8,8,12,.45)"; g.fillRect(0, 0, W, H);
  let y = 760;
  if (img && ["song", "find"].includes(kind)) { g.save(); g.beginPath(); g.roundRect(190, 330, 700, 700, 28); g.clip(); g.drawImage(img, 190, 330, 700, 700); g.restore(); y = 1160; }
  g.fillStyle = "#fff"; g.font = `800 82px ${head}`;
  let line = "";
  for (const word of says.split(" ")) {
    if (g.measureText(`${line} ${word}`).width > W - 180 && line) { g.fillText(line, 90, y); y += 100; line = word; } else line = line ? `${line} ${word}` : word;
  }
  g.fillText(line, 90, y);
  g.font = `700 40px ${head}`; g.fillStyle = v("--beam", "#1ed760"); g.fillText("Pulsar", 90, 1810);
  g.fillStyle = "rgba(255,255,255,.75)"; g.font = `500 40px ${body}`; g.textAlign = "right"; g.fillText(String(w.year), W - 90, 1810);
  showPicture(c, `My ${w.year}`, says);
}

// ---------- the map of artists ----------
export async function map(main, id, alive, onLeave) {
  const first = await api(`/api/artist-map/${encodeURIComponent(id)}`);
  if (!alive()) return;
  main.innerHTML = `<div class="page look map-page"><div class="map-head"><a class="look-back" href="#/artist/${esc(id)}">${esc(first.name)}</a><h1 class="page-title">Family tree</h1></div>
    <div class="map" data-map><svg aria-hidden="true"></svg><div class="map-dots"></div>
      <div class="map-zoom"><button class="icon-btn" data-zoom="1.25" aria-label="Closer"><svg><use href="#i-plus"/></svg></button><button class="icon-btn" data-zoom="0.8" aria-label="Further"><svg><use href="#i-minus"/></svg></button></div></div>
    <div class="map-card" data-card></div></div>`;
  const box = $("[data-map]", main), layer = $(".map-dots", box), svg = $("svg", box);
  const dots = new Map(), lines = [];
  let view = { x: 0, y: 0, k: 1 }, chosen = null, heat = 1, frame = 0;

  const add = (a, near) => {
    let d = dots.get(a.id);
    if (!d) {
      const turn = Math.random() * 6.28;
      d = { ...a, x: (near?.x ?? 0) + Math.cos(turn) * 60, y: (near?.y ?? 0) + Math.sin(turn) * 60, vx: 0, vy: 0, size: Math.min(92, 54 + Math.sqrt(a.songs) * 6) };
      d.el = document.createElement("button");
      d.el.className = `map-dot${a.songs || a.following ? " yours" : ""}`;
      d.el.style.setProperty("--size", `${d.size}px`);
      d.el.dataset.id = a.id;
      d.el.innerHTML = `${coverHTML(a.cover, { round: true })}<span>${esc(a.name)}</span>`;
      layer.append(d.el);
      dots.set(a.id, d);
    }
    if (near && !lines.some((l) => (l.a === near && l.b === d) || (l.a === d && l.b === near))) {
      const el = document.createElementNS("http://www.w3.org/2000/svg", "line");
      svg.append(el);
      lines.push({ a: near, b: d, el });
    }
    return d;
  };
  const place = () => {
    const w = box.clientWidth / 2, h = box.clientHeight / 2, sx = (d) => w + (d.x + view.x) * view.k, sy = (d) => h + (d.y + view.y) * view.k;
    dots.forEach((d) => { d.el.style.transform = `translate(${sx(d)}px, ${sy(d)}px) translate(-50%, -50%) scale(${Math.min(1.15, Math.max(0.55, view.k))})`; });
    lines.forEach(({ a, b, el }) => { el.setAttribute("x1", sx(a)); el.setAttribute("y1", sy(a)); el.setAttribute("x2", sx(b)); el.setAttribute("y2", sy(b)); });
  };
  const step = () => {
    const all = [...dots.values()];
    for (const d of all) for (const o of all) {
      if (d === o) continue;
      const dx = d.x - o.x || 0.1, dy = d.y - o.y || 0.1, r2 = dx * dx + dy * dy, near = (d.size + o.size) / 2 + 46;
      const push = Math.min(12, 9000 / r2) + (r2 < near * near ? 3 : 0), r = Math.sqrt(r2);
      d.vx += (dx / r) * push; d.vy += (dy / r) * push;
    }
    for (const { a, b } of lines) {
      const dx = b.x - a.x, dy = b.y - a.y, r = Math.hypot(dx, dy) || 1, pull = (r - 170) * 0.03;
      a.vx += (dx / r) * pull; a.vy += (dy / r) * pull; b.vx -= (dx / r) * pull; b.vy -= (dy / r) * pull;
    }
    for (const d of all) { if (!d.pinned) { d.x += d.vx * heat; d.y += d.vy * heat; } d.vx *= 0.55; d.vy *= 0.55; }
    heat *= 0.985;
  };
  const loop = () => { step(); place(); frame = heat > 0.02 && box.isConnected ? requestAnimationFrame(loop) : 0; };
  const warm = () => {
    heat = 1;
    if (still()) { for (let i = 0; i < 260; i++) step(); place(); return; }
    if (!frame) frame = requestAnimationFrame(loop);
  };
  const card = (d, r) => {
    const el = $("[data-card]", main);
    el.innerHTML = `${coverHTML(d.cover, { round: true })}<span><b>${esc(d.name)}</b><small>${d.songs ? `You have ${plural(d.songs, "song")}` : "New to you"}${d.following ? ", and you follow them" : ""}</small></span>
      <button class="pill small" data-play>Play</button><a class="ghost small" href="#/artist/${esc(d.id)}">Go to artist</a>`;
    $("[data-play]", el).onclick = () => (r.tracks.length ? ctx.play(store.absorb(r.tracks), 0) : toast("No songs found for them"));
  };
  const open = async (id_, r) => {
    const d = dots.get(id_);
    chosen?.el.classList.remove("on");
    chosen = d;
    d.el.classList.add("on");
    if (!r && !d.near) { d.el.classList.add("busy"); r = await attempt(() => api(`/api/artist-map/${encodeURIComponent(id_)}`)); d.el.classList.remove("busy"); }
    if (!alive()) return;
    if (r) d.near = r;
    if (!d.near || chosen !== d) return;
    d.near.near.forEach((a) => add(a, d));
    card(d, d.near);
    warm();
    const to = { x: -d.x, y: -d.y }, from = { ...view }, t0 = performance.now();
    const glide = (t) => { const p = still() ? 1 : Math.min(1, (t - t0) / 500), q = 1 - (1 - p) ** 3; view.x = from.x + (to.x - from.x) * q; view.y = from.y + (to.y - from.y) * q; place(); if (p < 1 && box.isConnected) requestAnimationFrame(glide); };
    requestAnimationFrame(glide);
  };
  const zoomBy = (f) => { view.k = Math.min(2, Math.max(0.35, view.k * f)); place(); };
  const fingers = new Map();
  let moved = 0, apart = 0;
  box.addEventListener("pointerdown", (e) => { fingers.set(e.pointerId, [e.clientX, e.clientY]); if (fingers.size === 1) moved = 0; apart = 0; });
  box.addEventListener("pointermove", (e) => {
    const was = fingers.get(e.pointerId);
    if (!was) return;
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
    if (fingers.size === 2) {
      const [a, b] = [...fingers.values()], now = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (apart) zoomBy(now / apart);
      apart = now; moved = 99;
      return;
    }
    const dx = e.clientX - was[0], dy = e.clientY - was[1];
    moved += Math.abs(dx) + Math.abs(dy);
    if (moved > 6 && !box.hasPointerCapture(e.pointerId)) box.setPointerCapture(e.pointerId);
    view.x += dx / view.k; view.y += dy / view.k;
    place();
  });
  const up = (e) => { fingers.delete(e.pointerId); apart = 0; };
  box.addEventListener("pointerup", up); box.addEventListener("pointercancel", up);
  box.addEventListener("wheel", (e) => { e.preventDefault(); zoomBy(e.deltaY < 0 ? 1.1 : 0.9); }, { passive: false });
  box.addEventListener("click", (e) => {
    const z = e.target.closest("[data-zoom]"), d = e.target.closest("[data-id]");
    if (z) return zoomBy(Number(z.dataset.zoom));
    if (d && moved < 7) open(d.dataset.id);
  });
  const sized = new ResizeObserver(place);
  sized.observe(box);
  onLeave(() => { cancelAnimationFrame(frame); sized.disconnect(); });
  view.k = Math.min(1, Math.max(0.6, Math.min(box.clientWidth, box.clientHeight) / 540));  // the first ring fits
  Object.assign(add(first), { pinned: true, x: 0, y: 0 });
  open(first.id, first);
}
