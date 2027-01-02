// What your listening adds up to: the story of one song, trophies, goals, where your artists are from,
// and the discography checklist.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { outlines } from "./geo.js";
import { $, $$, artists, attempt, coverHTML, esc, openDialog, plural, starsHTML, toast } from "./ui.js";

let ctx;
export const init = (k) => { ctx = k.ctx; };
const day = (s) => new Date(s * 1000).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" });
const n = (x) => x.toLocaleString();
const land = (c) => { try { return new Intl.DisplayNames(undefined, { type: "region" }).of(c); } catch { return c; } };

// ---------- the story of a song ----------
let told = null;
export function open(t) { told = t; const to = `#/story/${encodeURIComponent(t.id)}`; location.hash === to ? ctx.go() : (location.hash = to); }
/** A song from its id alone (a link you kept, or a reload): your library knows it. */
const known = async (id) => (told?.id === id ? told : (await api(`/api/songs/${encodeURIComponent(id)}/track`).catch(() => null))?.track);
export async function story(main, id, alive) {
  const t = await known(decodeURIComponent(id));
  if (!t) throw new Error("That song isn't in your library or your history.");
  const s = await post("/api/song/story", store.clean(t));
  if (!alive()) return;
  const says = [];
  const add = (at, icon, text) => at && says.push({ at, icon, text });
  s.sent.forEach((x) => add(x.at, "i-send", `<b>${esc(x.from)}</b> sent it to you${x.text ? `: "${esc(x.text)}"` : ""}`));
  if (s.count) add(s.plays[0], "i-play", "You heard it for the first time");
  [10, 50, 100, 250, 500, 1000].forEach((m) => s.count >= m && add(s.plays[m - 1], "i-star", `Play number ${n(m)}`));
  add(s.liked, "i-heart", "You liked it");
  s.lists.forEach((l) => add(l.at, "i-library", `Went into <a href="#/playlist/${esc(l.id)}">${esc(l.name)}</a>`));
  if (s.apart) add(s.apart.to, "i-clock", `Came back after ${plural(s.apart.days, "day")} without it`);
  if (s.best_day) add(new Date(`${s.best_day.day}T12:00`) / 1000, "i-repeat", `Your biggest day with it: ${plural(s.best_day.plays, "play")}`);
  if (s.count > 1) add(s.plays.at(-1), "i-play", "The last time you played it");
  says.sort((a, b) => a.at - b.at);
  const undated = s.lists.filter((l) => !l.at), months = Object.entries(s.months), most = Math.max(1, ...Object.values(s.months));
  const all = [];
  if (months.length > 1) { const [y, m] = months[0][0].split("-").map(Number), last = months.at(-1)[0]; for (let d = new Date(y, m - 1, 1), k; (k = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`) <= last && all.length < 400; d.setMonth(d.getMonth() + 1)) all.push([k, s.months[k] ?? 0]); }
  main.innerHTML = `<div class="page look song-story"><header>${coverHTML(t.cover)}<div><p class="hero-kind">The story of</p><h1 class="page-title">${esc(t.title)}</h1><p class="page-sub">${esc(artists(t))}</p>${s.stars ? starsHTML(s.stars) : ""}
      <div class="marks-act"><button class="pill" data-play>Play</button></div></div></header>
    ${s.count ? `<div class="look-top">
      <div class="stat-card"><span class="stat-name">Plays</span><strong class="stat-big">${n(s.count)}</strong><small>${s.rank ? `number ${n(s.rank)} of all your songs` : ""}</small></div>
      <div class="stat-card"><span class="stat-name">Time together</span><strong class="stat-big">${s.minutes >= 120 ? n(Math.round(s.minutes / 60)) : n(s.minutes)}</strong><small>${s.minutes >= 120 ? "hours" : "minutes"}${s.hour !== null ? `, mostly around ${new Date(2020, 0, 1, s.hour).toLocaleTimeString(undefined, { hour: "numeric" })}` : ""}</small></div>
      <div class="stat-card"><span class="stat-name">Skipped</span><strong class="stat-big">${n(s.skips)}</strong><small>${s.skips ? "times" : "times, not once"}</small></div></div>
      ${all.length > 1 ? `<h2 class="shelf-title">Month by month</h2><div class="story-bars" role="img" aria-label="Plays each month, from ${esc(all[0][0])} to ${esc(all.at(-1)[0])}">${all.map(([k, v]) => `<i style="--h:${v / most}" title="${new Date(`${k}-15`).toLocaleDateString(undefined, { month: "long", year: "numeric" })}: ${plural(v, "play")}"></i>`).join("")}</div><div class="story-ends"><span>${esc(all[0][0].slice(0, 4))}</span><span>${esc(all.at(-1)[0].slice(0, 4))}</span></div>` : ""}` : `<p class="lede">You haven't played this one yet.</p>`}
    ${s.note ? `<blockquote class="story-note">${esc(s.note)}</blockquote>` : ""}
    ${says.length ? `<ol class="story-line">${says.map((x) => `<li><svg aria-hidden="true"><use href="#${x.icon}"/></svg><time>${day(x.at)}</time><span>${x.text}</span></li>`).join("")}</ol>` : ""}
    ${undated.length ? `<p class="page-sub">Also in ${undated.map((l) => `<a href="#/playlist/${esc(l.id)}">${esc(l.name)}</a>`).join(", ")}.</p>` : ""}
    ${s.tags.length ? `<div class="chips flat">${s.tags.map((x) => `<span class="chip">${esc(x)}</span>`).join("")}</div>` : ""}
    ${s.near.length ? `<h2 class="shelf-title">You play it next to</h2><ul class="story-near">${s.near.map((x) => `<li><b>${esc(x.title)}</b> <small>${esc(x.artist)}, ${plural(x.times, "time")}</small></li>`).join("")}</ul>` : ""}
    ${s.count > 1 ? `<details class="story-all"><summary>Every play</summary><ul>${s.plays.slice().reverse().slice(0, 500).map((at) => `<li>${new Date(at * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</li>`).join("")}</ul></details>` : ""}</div>`;
  $("[data-play]", main).onclick = () => ctx.play([t], 0, { source: null });
}

// ---------- trophies ----------
export async function trophies(main, _, alive) {
  const { trophies: all } = await api("/api/trophies");
  if (!alive()) return;
  const got = all.filter((t) => t.at).sort((a, b) => b.at - a.at), left = all.filter((t) => !t.at).sort((a, b) => b.now / b.goal - a.now / a.goal);
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/look">Look back</a><h1 class="page-title">Trophies</h1><p class="lede">${got.length} of ${all.length}. They count everything you ever played, history from other apps too.</p>
    ${got.length ? `<ul class="trophies">${got.map((t) => `<li class="got${t.silly ? " silly" : ""}"><svg aria-hidden="true"><use href="#i-star"/></svg><b>${esc(t.name)}</b><span>${esc(t.what)}</span><small>${day(t.at)}</small></li>`).join("")}</ul>` : ""}
    ${left.length ? `<h2 class="shelf-title">Still to get</h2><ul class="trophies">${left.map((t) => `<li><svg aria-hidden="true"><use href="#i-star"/></svg><b>${esc(t.name)}</b><span>${esc(t.what)}</span>${t.goal > 1 ? `<i class="part-line" style="--p:${t.now / t.goal}"></i><small>${n(t.now)} of ${n(t.goal)}</small>` : ""}</li>`).join("")}</ul>` : ""}</div>`;
}
export async function news() {
  const r = await api("/api/trophies/new").catch(() => null);
  r?.trophies.slice(0, 3).forEach((t, i) => setTimeout(() => toast(`New trophy: ${t.name}. ${t.what}`, { action: "See them all", run: () => (location.hash = "#/trophies") }), i * 4500));
}

// ---------- goals ----------
const ring = (g) => { const p = Math.min(1, g.now / g.target); return `<li class="${p >= 1 ? "done" : ""}"><svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="27"/><circle class="run" cx="32" cy="32" r="27" pathLength="1" style="--p:${p}"/></svg><span><b>${p >= 1 ? "Done" : `${n(g.now)} of ${n(g.target)}`}</b><small>${esc(g.unit)} this ${g.each}</small></span></li>`; };
export async function drawGoals(box, alive) {
  const r = await api("/api/goals").catch(() => null);
  if (!r?.goals.length || !alive() || !box.isConnected) return;
  box.innerHTML = `<button class="goals" aria-label="Your goals. Change them"><ul>${r.goals.map(ring).join("")}</ul></button>`;
  $(".goals", box).onclick = () => editGoals(r, () => { box.innerHTML = ""; drawGoals(box, alive); });
}
export async function editGoals(r = null, done = null) {
  r ??= await attempt(() => api("/api/goals"));
  if (!r) return;
  const d = openDialog("goals-dialog", "sift-dialog"), on = Object.fromEntries(r.goals.map((g) => [g.kind, g.target]));
  d.innerHTML = `<form method="dialog"><h2>Listening goals</h2><p class="page-sub">Small rings on Home that fill while you listen. Nothing happens if you miss one.</p>
    ${r.kinds.map((k) => `<div class="goal-row"><label class="switch"><input type="checkbox" name="${k.kind}"${on[k.kind] ? " checked" : ""}>${esc(k.name)}</label><label><input type="number" inputmode="numeric" min="1" max="100000" name="n-${k.kind}" value="${on[k.kind] ?? k.usual}" aria-label="${esc(k.name)} each ${k.each}"> a ${k.each}</label></div>`).join("")}
    <div class="dialog-actions"><button type="button" class="ghost" data-close>Cancel</button><button class="pill">Save</button></div></form>`;
  $("[data-close]", d).onclick = () => d.close();
  $("form", d).onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target, goals = Object.fromEntries(r.kinds.filter((k) => f[k.kind].checked).map((k) => [k.kind, Math.max(1, Math.round(Number(f[`n-${k.kind}`].value) || k.usual))]));
    const saved = await attempt(() => api("/api/goals", { method: "PUT", body: { goals } }));
    if (!saved) return;
    d.close();
    done ? done() : toast(Object.keys(goals).length ? "Your goals are on Home" : "No goals. Just music.");
  };
  d.showModal();
}

// ---------- where your artists are from ----------
export async function world(main, _, alive) {
  const [first, map] = await Promise.all([api("/api/world"), outlines()]);
  if (!alive()) return;
  let w = first, picked = null;
  const shape = (c, d) => (typeof d === "string" ? `<path data-c="${c}" d="${d}"><title>${esc(land(c))}</title></path>` : `<circle data-c="${c}" cx="${d[0]}" cy="${d[1]}" r="2.6"><title>${esc(land(c))}</title></circle>`);
  main.innerHTML = `<div class="page look world-page"><a class="look-back" href="#/look">Look back</a><h1 class="page-title">Where your artists are from</h1>
    <p class="lede" aria-live="polite"></p>
    <div class="world"><div><svg viewBox="0 0 1000 480" role="img" aria-label="A map of the world">${Object.entries(map).map(([c, d]) => shape(c, d)).join("")}</svg></div><button class="ghost small" data-zoom aria-pressed="false">Zoom in</button></div>
    <div class="world-pick" aria-live="polite"></div>
    <h2 class="shelf-title" hidden>Your countries</h2><div class="chips flat world-list"></div></div>`;
  const pick = (c) => {
    picked = c;
    const x = w.countries[c], box = $(".world-pick", main);
    $$("[data-c]", main).forEach((e) => { e.classList.toggle("picked", e.dataset.c === c); });
    box.innerHTML = `<h2>${esc(land(c))}</h2>${x ? `<p class="page-sub">${plural(x.artists, "artist")}, ${plural(x.plays, "play")}</p><ul class="world-top">${x.top.map((a) => `<li><a href="${a.id ? `#/artist/${esc(a.id)}` : `#/search/${encodeURIComponent(a.name)}`}">${coverHTML(a.cover, { round: true })}<span><b>${esc(a.name)}</b><small>${plural(a.plays, "play")}</small></span></a></li>`).join("")}</ul>` : `<p class="page-sub">Nobody from here yet.</p>`}`;
  };
  const draw = () => {
    const have = Object.keys(w.countries).sort((a, b) => w.countries[b].artists - w.countries[a].artists), most = Math.max(1, ...have.map((c) => w.countries[c].artists));
    const so = have.length ? `${plural(have.length, "country").replace("countrys", "countries")} so far.` : w.on ? "The map fills in as Pulsar looks your artists up." : "";
    const more = w.on ? `Still looking up ${w.looking ? plural(w.looking, "artist") : "your artists"}, a few seconds each. You can leave this page.`
      : w.failed ? `MusicBrainz, where Pulsar looks this up, didn't answer. <button class="ghost small" data-again>Try again</button>`
      : have.length ? "" : `Play some music first, or <a href="#/import"><b>import your history</b></a>.`;
    $(".lede", main).innerHTML = `${so} ${more}`;
    $$("[data-c]", $("svg", main)).forEach((e) => {
      const x = w.countries[e.dataset.c];
      e.classList.toggle("on", !!x);
      if (x) e.style.setProperty("--k", (0.35 + 0.65 * Math.sqrt(x.artists / most)).toFixed(2));
    });
    $(".shelf-title", main).hidden = !have.length;
    const list = $(".world-list", main), focused = list.contains(document.activeElement) ? document.activeElement.dataset.c : null;
    list.innerHTML = have.map((c) => `<button class="chip${c === picked ? " picked" : ""}" data-c="${c}">${esc(land(c))} <small>${n(w.countries[c].artists)}</small></button>`).join("");
    if (focused) $(`[data-c="${focused}"]`, list)?.focus();
    if (!picked && have[0]) pick(have[0]);
  };
  const follow = async () => {  // while artists are being looked up, the map fills in by itself
    while (w.on) {
      await new Promise((go) => setTimeout(go, 5000));
      if (!alive()) return;
      const r = await api("/api/world?look=false").catch(() => ({ ...w, on: false, failed: true }));
      if (!alive()) return;
      w = r;
      draw();
    }
  };
  $(".world-page", main).onclick = async (e) => {
    const c = e.target.closest("[data-c]")?.dataset.c, b = e.target.closest("button");
    if (c) return pick(c);
    if (b?.dataset.again !== undefined) {
      b.disabled = true;
      const r = await attempt(() => api("/api/world"));
      if (!alive()) return;
      if (!r) { b.disabled = false; return; }
      w = r;
      draw();
      follow();
    }
    if (b?.dataset.zoom !== undefined) {
      const box = $(".world > div", main), big = box.classList.toggle("big"), edge = box.getBoundingClientRect();
      b.setAttribute("aria-pressed", String(big));
      b.textContent = big ? "Zoom out" : "Zoom in";
      const at = big && picked ? $(`svg [data-c="${picked}"]`, main)?.getBoundingClientRect() : null;  // onto the country you picked
      if (at) box.scrollTo(at.x + at.width / 2 - edge.x - edge.width / 2, at.y + at.height / 2 - edge.y - edge.height / 2);
    }
  };
  draw();
  follow();
}

// ---------- the discography checklist ----------
export async function discography(main, id, alive) {
  main.innerHTML = `<div class="page look"><h1 class="page-title">Discography</h1><p class="empty"><span class="spinner" aria-hidden="true"></span> Looking at every album…</p></div>`;
  const d = await api(`/api/discography/${encodeURIComponent(id)}`);
  if (!alive()) return;
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/artist/${esc(id)}">${esc(d.name)}</a><h1 class="page-title">${esc(d.name)}, every album</h1>
    ${d.albums.length ? `<div class="disco-sum"><strong>${d.percent}%</strong><i class="part-line" style="--p:${d.percent / 100}"></i><span>${d.done} of ${plural(d.albums.length, "album")} finished</span></div>` : ""}
    <ul class="disco">${d.albums.map((a, i) => `<li class="${a.done ? "done" : ""}"><button class="tick" data-tick="${i}" aria-pressed="${a.done}" aria-label="${esc(a.title)}: ${a.done ? "finished" : "mark as finished"}"><svg><use href="#i-check"/></svg></button><a href="#/album/${esc(a.id)}">${coverHTML(a.cover)}<span><b>${esc(a.title)}</b><small>${esc([a.year ?? a.subtitle, a.ticked && a.heard < a.total ? "ticked by you" : a.total ? `${a.heard} of ${a.total} heard` : ""].filter(Boolean).join(", "))}</small><i class="part-line" style="--p:${a.done ? 1 : a.total ? a.heard / a.total : 0}"></i></span></a></li>`).join("")}</ul>
    ${d.albums.length ? `<p class="fine">Albums tick themselves off when you've heard every song. Heard one somewhere else? Tick it yourself.</p>` : `<p class="empty">Only singles on their page so far, no albums.</p>`}</div>`;
  $$("[data-tick]", main).forEach((b) => { b.onclick = async () => {
    const a = d.albums[b.dataset.tick];
    if (a.done && !a.ticked) return toast("You've heard every song on this one");
    if (await attempt(() => api(`/api/discography/album/${a.id}`, { method: "PUT", body: { on: !a.ticked } }))) ctx.go();
  }; });
}
