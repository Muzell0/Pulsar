// Looking back: on this day, a calendar of your listening, any month you like, streaks, milestones,
// the history other apps kept, what each app gets used for, and your stats as a picture.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { $, $$, esc, art, artists, ask, attempt, confirmBox, coverHTML, openDialog, plural, toast } from "./ui.js";
import { readable } from "./tint.js";
import { editGoals } from "./lore.js";

let kit;  // { ctx, TrackList }
export const init = (k) => { kit = k; };

const n = (x) => Number(x).toLocaleString();
const long = (d) => new Date(d).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" });
const at = (s) => new Date(s * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
const months = Array.from({ length: 12 }, (_, i) => new Date(2024, i, 1).toLocaleDateString(undefined, { month: "short" }));
const pad = (x) => String(x).padStart(2, "0");

/** Rows with a cover, a name and a line of your choosing. Click plays from there. */
export const rowsHTML = (key, list, line) => `<ol class="look-rows">${list.map((t, i) => `<li><button data-play="${key}.${i}" aria-label="Play ${esc(t.title)}">${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></span><i>${line(t)}</i></button></li>`).join("")}</ol>`;

export function wire(main, lists) {
  Object.values(lists).forEach((l) => store.absorb(l));
  main.addEventListener("click", (e) => {
    const b = e.target.closest("[data-play]");
    if (!b) return;
    const [key, i] = b.dataset.play.split(".");
    kit.ctx.play(lists[key], Number(i), { source: { href: location.hash, title: $(".page-title", main)?.textContent || "Look back", kind: "Your listening" } });
  });
}

// ---------- the calendar ----------
/** Every day of a year as a grid of weeks, darker where there was more music. */
export function calendarHTML(days, year, today = new Date()) {
  const start = new Date(year, 0, 1), lead = (start.getDay() + 6) % 7, cells = [];
  const most = Math.max(1, ...Object.values(days).map((d) => d[1]));
  for (let d = new Date(start); d.getFullYear() === year; d.setDate(d.getDate() + 1)) {
    const key = `${year}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, [plays, minutes] = days[key] ?? [0, 0];
    const level = minutes ? Math.min(4, 1 + Math.floor((minutes / most) * 3.999)) : 0;
    const words = `${long(d)}: ${plays ? `${plural(plays, "play")}, ${plural(minutes, "minute")}` : "no music"}`;
    cells.push(d > today ? "<i></i>" : plays ? `<button data-day="${key}" data-level="${level}" title="${esc(words)}" aria-label="${esc(words)}"></button>` : `<i data-level="0" title="${esc(words)}"></i>`);
  }
  const heads = months.map((m, i) => `<span style="grid-column:${1 + Math.floor((lead + Math.round((new Date(year, i, 1) - start) / 864e5)) / 7)}">${esc(m)}</span>`).join("");
  return `<div class="cal"><div class="cal-months" aria-hidden="true">${heads}</div><div class="cal-days">${`<i style="visibility:hidden"></i>`.repeat(lead)}${cells.join("")}</div></div>`;
}

export async function look(main, arg, alive) {
  if (/^\d{4}-\d\d(-\d\d)?$/.test(arg)) return timeMachine(main, arg, alive);
  const d = await api(`/api/past/look?year=${/^\d{4}$/.test(arg) ? arg : 0}`);
  if (!alive()) return;
  if (!d.plays) {
    main.innerHTML = `<div class="page look"><h1 class="page-title">Look back</h1><p class="empty">Play some music and it adds up here. Or bring years of it at once: <a href="#/import"><b>import your Spotify, YouTube or Last.fm history</b></a>.</p></div>`;
    return;
  }
  const s = d.streak, lists = { mile: d.milestones, first: d.firsts, liked: d.liked, gone: d.dropped, ...Object.fromEntries(d.day.map((x) => [`d${x.year}`, x.tracks])) };
  const has = new Set(Object.keys(d.calendar).map((k) => Number(k.slice(5, 7))));
  main.innerHTML = `<div class="page look">
    <h1 class="page-title">Look back</h1>
    <p class="lede">${plural(d.plays, "play")} since ${at(d.since)}. <a href="#/import">Add another app's history</a> or see <a href="#/apps">what each app gets used for</a>.</p>
    <div class="look-doors"><a href="#/wrapped${d.stories.length ? `/${d.stories[0]}` : ""}"><b>Wrapped${d.stories.length ? ` ${d.stories[0]}` : ""}</b><small>Your year as a story</small></a><a href="#/chart"><b>Your weekly chart</b><small>A top 40, new every Friday</small></a><a href="#/ask"><b>Ask</b><small>About your listening, in your own words</small></a><a href="#/versus"><b>Two years</b><small>What rose, what vanished</small></a><a href="#/river"><b>River of genres</b><small>Your taste across the years</small></a><a href="#/yearbook"><b>Yearbook</b><small>Your year on paper</small></a><a href="#/places"><b>Where you were</b><small>The songs of each place</small></a><a href="#/when"><b>When you play what</b><small>Your week, hour by hour</small></a><a href="#/eras"><b>Your eras</b><small>The phases you went through</small></a><a href="#/trophies"><b>Trophies</b><small>What it all adds up to</small></a><a href="#/world"><b>Your world map</b><small>Where your artists are from</small></a><a href="#/games"><b>Games</b><small>Play with your own music</small></a><button data-goals><b>Goals</b><small>Rings that fill on Home</small></button></div>
    <div class="look-top">
      <div class="stat-card"><span class="stat-name">Streak</span><strong class="stat-big">${n(s.now)}</strong><small>${s.now ? `${s.now === 1 ? "day" : "days in a row"} with music${s.played_today ? "" : ". Play something today to keep it"}` : "Play something today to start one"}</small></div>
      <div class="stat-card"><span class="stat-name">Longest streak</span><strong class="stat-big">${n(s.best)}</strong><small>days in a row${s.best_end ? `, up to ${at(new Date(`${s.best_end}T12:00`) / 1000)}` : ""}</small></div>
      <div class="stat-card"><span class="stat-name">Days with music</span><strong class="stat-big">${n(s.days)}</strong><small>since ${at(d.since)}</small></div>
      <div class="stat-card" data-month="artists"><span class="stat-name">New artists</span><strong class="stat-big">…</strong><small>you hadn't played before this month</small></div>
      <div class="stat-card" data-month="albums"><span class="stat-name">Albums finished</span><strong class="stat-big">…</strong><small>heard all the way through this month</small></div>
    </div>
    <h2 class="shelf-title">On this day</h2>
    ${d.day.length ? d.day.map((x) => `<h3>${x.year}<small>${plural(new Date().getFullYear() - x.year, "year")} ago, ${plural(x.plays, "play")}</small></h3>${rowsHTML(`d${x.year}`, x.tracks, (t) => (t.plays > 1 ? plural(t.plays, "play") : ""))}`).join("")
      : `<p class="lede">Nothing from ${new Date().toLocaleDateString(undefined, { month: "long", day: "numeric" })} in earlier years yet.</p>`}
    <div class="look-year"><h2 class="shelf-title">Your ${d.year}</h2><div class="chips flat">${d.years.map((y) => `<a class="chip" href="#/look/${y}" ${y === d.year ? 'aria-current="page"' : ""}>${y}</a>`).join("")}</div></div>
    ${calendarHTML(d.calendar, d.year)}
    <h3>Time machine<small>Pick a month to go back to</small></h3>
    <div class="look-months">${months.map((m, i) => (has.has(i + 1) ? `<a class="chip" href="#/look/${d.year}-${pad(i + 1)}">${esc(m)}</a>` : `<span class="chip" aria-disabled="true">${esc(m)}</span>`)).join("")}</div>
    ${d.milestones.length ? `<h2 class="shelf-title">Milestones</h2>${rowsHTML("mile", d.milestones, (t) => `<b>${n(t.plays)}</b> plays<small>${at(t.at)}</small>`)}` : ""}
    <h2 class="shelf-title">First and last</h2><p class="lede">Your most played songs, and when each one started.</p>
    ${rowsHTML("first", d.firsts, (t) => `${plural(t.plays, "play")}<small>${at(t.first)} to ${at(t.last)}</small>`)}
    ${d.liked.length ? `<h3>The first song you ever liked</h3>${rowsHTML("liked", d.liked, (t) => at(t.at))}` : ""}
    ${d.dropped.length ? `<h3>Dropped<small>You played these a lot, and not once in the last year</small></h3>${rowsHTML("gone", d.dropped, (t) => `${plural(t.plays, "play")}<small>last on ${at(t.last)}</small>`)}` : ""}
  </div>`;
  $("[data-goals]", main).onclick = () => editGoals();
  wire($(".look", main), lists);
  $(".cal", main).addEventListener("click", (e) => { const b = e.target.closest("[data-day]"); if (b) location.hash = `#/look/${b.dataset.day}`; });
  api("/api/past/month").catch(() => null).then((m) => $$("[data-month]", main).forEach((c) => (m ? ($("strong", c).textContent = n(m[c.dataset.month])) : c.remove())));
  const box = $(".cal", main);  // this year: today is at the right end
  if (d.year === new Date().getFullYear()) box.scrollLeft = (new Date().getMonth() / 12) * box.scrollWidth - box.clientWidth / 2;
}

async function timeMachine(main, when, alive) {
  const d = await api(`/api/past/time/${when}`);
  if (!alive()) return;
  const [y, m, day] = when.split("-").map(Number), date = new Date(y, m - 1, day || 1, 12);
  const name = day ? long(date) : date.toLocaleDateString(undefined, { month: "long", year: "numeric" });
  const step = (by) => { const x = new Date(y, m - 1 + (day ? 0 : by), (day || 1) + (day ? by : 0), 12); return x > new Date() ? null : `#/look/${x.getFullYear()}-${pad(x.getMonth() + 1)}${day ? `-${pad(x.getDate())}` : ""}`; };
  const go = (by, icon, word) => (step(by) ? `<a class="round-btn" href="${step(by)}" aria-label="${word}"><svg><use href="#${icon}"/></svg></a>` : `<span class="round-btn" aria-disabled="true"><svg><use href="#${icon}"/></svg></span>`);
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/look/${y}">Look back</a>
    <div class="week-head"><div><h1 class="page-title">${name}</h1></div>${go(-1, "i-chev-left", "Earlier")}${go(1, "i-chev-right", "Later")}</div>
    ${d.plays ? `<p class="lede">${plural(d.plays, "play")}, about ${plural(d.minutes, "minute")}. Mostly ${d.artists.slice(0, 3).map(([a]) => `<b>${esc(a)}</b>`).join(", ")}.</p>
      <div class="marks-act"><button class="pill" data-all>Play</button><button class="ghost" data-save>Save as a playlist</button><button class="ghost" data-pic>Make a picture</button></div>
      <h2 class="shelf-title">Most played</h2>${rowsHTML("top", d.tracks, (t) => plural(t.plays, "play"))}
      ${d.new.length ? `<h2 class="shelf-title">Heard for the first time</h2>${rowsHTML("fresh", d.new, () => "")}${d.new_count > d.new.length ? `<p class="lede">And ${n(d.new_count - d.new.length)} more.</p>` : ""}` : ""}`
    : `<p class="empty">No music on record for ${name}.</p>`}</div>`;
  if (!d.plays) return;
  const page = $(".look", main);
  wire(page, { top: d.tracks, fresh: d.new });
  $("[data-all]", page).addEventListener("click", () => kit.ctx.play(d.tracks, 0));
  $("[data-save]", page).addEventListener("click", () => save(name, d.tracks));
  $("[data-pic]", page).addEventListener("click", () => picture({ title: name, big: n(d.minutes), unit: "minutes of music", songs: d.tracks, names: d.artists.map(([a]) => a) }));
}

export async function save(name, tracks) {
  const r = await attempt(() => post("/api/past/save", { name, tracks: tracks.map((t) => ({ ...store.clean(t), artists: t.artists })) }));
  if (!r) return;
  if (!r.job) { await store.refreshLibrary(); toast(`Saved ${name}`, { action: "Open it", run: () => (location.hash = `#/playlist/${r.id}`) }); return; }
  toast(`Looking up ${plural(r.job.total, "song")}. ${name} shows up in Your Library when it's done.`);
  const poll = setInterval(async () => {
    const j = await api(`/api/import/jobs/${r.job.id}`).catch(() => null);
    if (j && j.status !== "running" && j.status !== "reading") { clearInterval(poll); store.refreshLibrary(); if (j.status === "done") toast(`${name} is in Your Library`); }
  }, 2000);
}

// ---------- stats as a picture ----------
const load = (src) => new Promise((done) => { if (!src) return done(null); const i = new Image(); i.onload = () => done(i); i.onerror = () => done(null); i.src = src; });

export async function picture({ title, big, unit, songs, names }) {
  const W = 1080, H = 1920, c = Object.assign(document.createElement("canvas"), { width: W, height: H }), g = c.getContext("2d");
  const css = getComputedStyle(document.documentElement), v = (k, or) => css.getPropertyValue(k).trim() || or;
  const body = v("--body", "sans-serif"), head = v("--display", body), beam = v("--beam", "#1ed760");
  const covers = await Promise.all(songs.slice(0, 5).map((t) => load(art(readable(t.cover)))));
  g.fillStyle = "#0b0b0f"; g.fillRect(0, 0, W, H);
  if (covers[0]) { g.filter = "blur(90px) saturate(1.5)"; g.globalAlpha = 0.65; g.drawImage(covers[0], -200, -200, W + 400, W + 400); g.filter = "none"; g.globalAlpha = 1; }
  const shade = g.createLinearGradient(0, 0, 0, H); shade.addColorStop(0, "rgba(11,11,15,.15)"); shade.addColorStop(0.62, "#0b0b0f"); g.fillStyle = shade; g.fillRect(0, 0, W, H);
  const fit = (text, x, y, max, font, color = "#fff") => { g.font = font; g.fillStyle = color; let s = String(text); while (s.length > 1 && g.measureText(s).width > max) s = `${s.replace(/…$/, "").slice(0, -1).trimEnd()}…`; g.fillText(s, x, y); };
  const tile = (img, x, y, s, r) => { g.save(); g.beginPath(); g.roundRect(x, y, s, s, r); g.clip(); if (img) { const m = Math.min(img.width, img.height); g.drawImage(img, (img.width - m) / 2, (img.height - m) / 2, m, m, x, y, s, s); } else { g.fillStyle = "#2a2a33"; g.fillRect(x, y, s, s); } g.restore(); };
  fit(title, 80, 150, W - 160, `700 52px ${head}`);
  fit(big, 80, 345, W - 160, `800 190px ${head}`, beam);
  fit(unit, 86, 415, W - 160, `500 42px ${body}`, "rgba(255,255,255,.8)");
  fit("Top songs", 80, 560, W, `700 40px ${head}`);
  songs.slice(0, 5).forEach((t, i) => { const y = 600 + i * 164; tile(covers[i], 80, y, 136, 16); fit(t.title, 248, y + 62, W - 330, `600 42px ${body}`); fit(artists(t), 248, y + 112, W - 330, `400 34px ${body}`, "rgba(255,255,255,.65)"); });
  fit("Top artists", 80, 1500, W, `700 40px ${head}`);
  names.slice(0, 5).forEach((a, i) => fit(`${i + 1}   ${a}`, 80, 1562 + i * 56, W - 160, `500 38px ${body}`, "rgba(255,255,255,.88)"));
  fit("Pulsar", 80, 1866, 400, `700 34px ${head}`, beam);

  showPicture(c, title, `${title}: ${big} ${unit}`);
}
/** A finished picture (a canvas), to save, copy or share. */
export async function showPicture(c, title, says) {
  const blob = await new Promise((r) => c.toBlob(r, "image/png"));
  const name = `${title.replace(/[^\p{L}\p{N} ,-]+/gu, "").trim() || "Pulsar"}.png`, file = new File([blob], name, { type: "image/png" });
  const d = openDialog("picture-dialog", "picture-dialog"), url = URL.createObjectURL(blob);
  const canShare = navigator.canShare?.({ files: [file] }) && matchMedia("(pointer: coarse)").matches;
  d.innerHTML = `<img src="${url}" alt="${esc(says)}"><div class="dialog-actions"><button class="ghost" data-close>Close</button>
    ${navigator.clipboard?.write && window.ClipboardItem ? `<button class="ghost" data-copy>Copy</button>` : ""}${canShare ? `<button class="pill" data-share>Share</button>` : `<a class="pill" href="${url}" download="${esc(name)}">Save picture</a>`}</div>`;
  d.onclick = async (e) => {
    if (e.target.closest("[data-close]")) d.close();
    if (e.target.closest("[data-copy]")) navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]).then(() => toast("Picture copied"), () => toast("Couldn't copy it. Save it instead."));
    if (e.target.closest("[data-share]")) navigator.share({ files: [file] }).catch(() => {});
  };
  d.addEventListener("close", () => URL.revokeObjectURL(url), { once: true });
  d.showModal();
}

// ---------- what each app gets used for ----------
export async function apps(main, _, alive) {
  const d = await api("/api/past/apps");
  if (!alive()) return;
  const money = (x) => x.toLocaleString(undefined, { minimumFractionDigits: x % 1 ? 2 : 0, maximumFractionDigits: 2 });
  const paid = d.apps.filter((a) => a.cost), worst = [...paid].sort((a, b) => a.hours - b.hours)[0];
  const left = Object.entries(d.names).filter(([k]) => k !== "pulsar" && !d.apps.some((a) => a.app === k));
  const verdict = paid.length < 1 ? "Put in what you pay each month, and Pulsar works out which one you'd miss least."
    : !worst.hours ? `<b>${esc(worst.name)}</b> costs ${money(worst.cost * 12)} a year and Pulsar has no plays from it in the last 12 months. If its history is imported, that's the one to cancel.`
      : paid.length > 1 ? `<b>${esc(worst.name)}</b> is the one you use least: ${plural(worst.hours, "hour")} in the last 12 months for ${money(worst.cost * 12)} a year.` : `${esc(worst.name)} comes to ${money(worst.per_hour)} for each hour you listened.`;
  main.innerHTML = `<div class="page look"><h1 class="page-title">Your apps</h1>
    <p class="lede">${verdict}</p>
    <section class="block"><h2>The last 12 months</h2>
      <ul class="app-rows">${d.apps.map((a) => `<li><div><b>${esc(a.name)}</b><small>${a.year ? `${plural(a.year, "play")}, ${a.hours.toLocaleString()} hours` : "No plays"}${a.last ? `. Last one ${at(a.last)}` : ""}</small></div>
        ${["pulsar", "lastfm"].includes(a.app) ? "<span>Free</span>" : `<span>${a.per_hour ? `<small>${money(a.per_hour)} an hour</small>` : ""}<button class="ghost small" data-cost="${esc(a.app)}" data-now="${a.cost || ""}" data-name="${esc(a.name)}">${a.cost ? `${money(a.cost)} a month` : "What does it cost?"}</button></span>`}</li>`).join("")}</ul>
      <div class="settings-row">${left.length ? `<label>Another one you pay for <select data-add><option value="">Pick an app</option>${left.map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>` : ""}</div>
      <p class="setting-sub">This only knows the history Pulsar has. <a href="#/import">Import each app's history</a> for a fair count.</p></section>
    <h2 class="shelf-title">Only in one app</h2>
    ${d.only.length ? `<p class="lede">Songs in one app's playlists and in none of the others. Save them as a Pulsar playlist before you cancel anything.</p>${d.only.map((o, i) => `<section class="block only-app"><div class="settings-row"><h2>${esc(o.name)}<small>${n(o.count)} of ${plural(o.total, "song")}</small></h2><button class="ghost" data-keep="${i}">Save as a playlist</button><button class="ghost" data-show="${i}" aria-expanded="false">Show them</button></div><div class="only-list" hidden></div></section>`).join("")}`
      : `<p class="lede">${d.apps.length > 1 ? "Nothing: everything from your other apps is in more than one place." : "Once <a href=\"#/import\"><b>your other apps are in Pulsar too</b></a>, this shows what only one of them has."}</p>`}</div>`;
  const setCost = async (app, name, now) => {
    const v = await ask({ title: `What does ${name} cost?`, text: "For one month. 0 if you stopped paying.", value: String(now ?? "") });
    if (v === null) return;
    const cost = Number(v.replace(",", ".").replace(/[^\d.]/g, ""));
    if (v === "" || !Number.isFinite(cost)) return toast("Type a number, like 11.99");
    if (await attempt(() => api("/api/past/apps/cost", { method: "PUT", body: { app, cost } }))) kit.ctx.go();
  };
  const keepOnly = async (o) => {
    const name = await ask({ title: "New playlist", value: `Only in ${o.name}`, ok: "Create" });
    const r = name && await attempt(() => post("/api/past/apps/save", { app: o.app, name }));
    if (!r) return;
    await store.refreshLibrary();
    toast(`Created ${name} with ${plural(r.count, "song")}`, { action: "Open it", run: () => (location.hash = `#/playlist/${r.id}`) });
  };
  main.onclick = (e) => {
    const c = e.target.closest("[data-cost]"), keep = e.target.closest("[data-keep]"), show = e.target.closest("[data-show]");
    if (c) setCost(c.dataset.cost, c.dataset.name, c.dataset.now);
    if (keep) keepOnly(d.only[keep.dataset.keep]);
    if (show) {
      const box = $(".only-list", show.closest(".only-app"));
      box.hidden = !box.hidden;
      show.setAttribute("aria-expanded", String(!box.hidden));
      show.textContent = box.hidden ? "Show them" : "Hide them";
      if (!box.childElementCount) {
        const o = d.only[show.dataset.show];
        new kit.TrackList(box, store.absorb(o.tracks));
        if (o.count > o.tracks.length) box.insertAdjacentHTML("beforeend", `<p class="setting-sub">These are the first ${n(o.tracks.length)}. Save as a playlist takes all ${n(o.count)}.</p>`);
      }
    }
  };
  $("[data-add]", main)?.addEventListener("change", (e) => e.target.value && setCost(e.target.value, d.names[e.target.value]));
}

// ---------- the Import page's part ----------
const HOW = {
  spotify: ["Spotify", "Every play since you made the account. Open <b>spotify.com/account/privacy</b>, tick <b>Extended streaming history</b>, and request it. The zip can take a few weeks to arrive, so ask today."],
  youtube: ["YouTube Music", "Open <b>takeout.google.com</b>, choose only <b>YouTube and YouTube Music</b>, keep only <b>history</b>, and set its format to <b>JSON</b>. It's usually ready the same day."],
  lastfm: ["Last.fm", "Type your username and a free key from <b>last.fm/api/account/create</b> (any app name works, copy the one called API key). A CSV from a Last.fm export site works above too."],
};
export const importHTML = () => `<section class="block" id="past-block"><h2>Your listening history</h2>
  <p>Every song you played in other apps, for <a href="#/look">Look back</a>, streaks, milestones and the time machine. It doesn't change your playlists.</p>
  <ul class="how-list">${Object.values(HOW).map(([name, how]) => `<li><b>${name}.</b> ${how}</li>`).join("")}</ul>
  <label class="drop" data-past-drop><b>Choose the history files or drop them here</b><span>The .zip as it came, or the .json, .html or .csv files</span><input type="file" multiple accept=".zip,.json,.html,.csv" hidden></label>
  <form class="inline-form" data-lastfm><input name="user" required placeholder="Last.fm username" aria-label="Last.fm username" autocomplete="off" spellcheck="false"><input name="key" placeholder="API key" aria-label="Last.fm API key" autocomplete="off" spellcheck="false"><button class="pill">Import</button></form>
  <div data-past-have></div></section>`;

export async function wireImport(main, alive) {
  const box = $("#past-block", main), have = $("[data-past-have]", box), drop = $("[data-past-drop]", box), form = $("[data-lastfm]", box);
  const draw = async () => {
    const s = await api("/api/past/sources").catch(() => null);
    if (!s || !alive()) return;
    if (s.lastfm.user && !form.user.value) form.user.value = s.lastfm.user;
    if (s.lastfm.key) form.key.placeholder = "Using the key you gave";
    const j = s.job;
    have.innerHTML = (j ? `<p class="setting-sub">${j.status === "running" ? `Reading Last.fm${j.pages ? `, page ${n(j.page)} of ${n(j.pages)}` : ""}…` : j.status === "failed" ? esc(j.error) : `Last.fm is up to date: ${plural(j.added, "new play")}.`}</p>` : "")
      + s.sources.map((x) => `<div class="settings-row"><b>${esc(x.name)}</b><span>${plural(x.plays, "play")}, ${at(x.first)} to ${at(x.last)}</span><button class="ghost small" data-forget="${esc(x.app)}" data-name="${esc(x.name)}">Remove</button></div>`).join("");
    if (j?.status === "running") setTimeout(() => alive() && draw(), 1500);
  };
  const send = async (files) => {
    if (!files.length) return;
    const words = $("b", drop), was = words.textContent, f = new FormData();
    [...files].forEach((x) => f.append("files", x));
    words.textContent = "Reading it. Big histories take a minute.";
    const r = await attempt(() => api("/api/past/import", { method: "POST", form: f }));
    words.textContent = was;
    if (r) { toast(r.added.map((a) => `${a.name}: ${plural(a.new, "new play")}`).join(". ")); draw(); }
  };
  $("input", drop).addEventListener("change", (e) => { send(e.target.files).then(() => { e.target.value = ""; }); });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); e.stopPropagation(); drop.classList.remove("over"); send(e.dataTransfer.files); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (await attempt(() => post("/api/past/lastfm", { user: form.user.value.trim(), key: form.key.value.trim() }))) { form.key.value = ""; draw(); }
  });
  have.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-forget]");
    if (b && await confirmBox(`Remove the ${b.dataset.name} history?`, "Your playlists and what Pulsar played stay. You can import it again.", "Remove") && await attempt(() => api(`/api/past/sources/${b.dataset.forget}`, { method: "DELETE" }))) draw();
  });
  draw();
}
