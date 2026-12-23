// Every music app you've used, in one library: show all of it or just one app's playlists, when
// things were made and found, copies in Spotify and YouTube Music, and the timeline.

import { gigHTML, showGig } from "./credits.js";
import { api, post } from "./api.js";
import { READABLE, claudePrompt, readAnswer } from "./answer.js";
import { $, $$, esc, plural, toast, attempt, confirmBox, copyText, coverHTML, openMenu, openDialog } from "./ui.js";
import * as store from "./store.js";
import { THEMES, look, setLook, themeOf } from "./theme.js";

export const NAMES = {
  spotify: "Spotify", youtube: "YouTube Music", soundcloud: "SoundCloud", applemusic: "Apple Music", amazon: "Amazon Music",
  tidal: "TIDAL", deezer: "Deezer", pandora: "Pandora", pulsar: "Pulsar",
};
const nameOf = (p) => (p === "pulsar" ? "Made in Pulsar" : NAMES[p] ?? p);
export const day = (at) => (at ? new Date(at * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "");

// ---------- which app's playlists to show (remembered per device) ----------
const KEY = "pulsar.from";
let from = "";  // "" every app, "design" the app this device looks like, or one app
try { from = localStorage.getItem(KEY) || ""; } catch {}
/** The app the design on this device belongs to, or null (Pulsar's own looks). */
export function designApp() {
  const base = themeOf().base ?? themeOf().id;
  return base === "ytmusic" ? "youtube" : NAMES[base] && base !== "pulsar" ? base : null;
}
export const showing = () => (from === "design" ? designApp() : from || null);
export function setFrom(v) {
  from = v;
  try { localStorage.setItem(KEY, v); } catch {}
  store.changed("library");
}
window.addEventListener("pulsar:theme", () => from === "design" && store.changed("library"));

/** Library items for the app picked: its playlists and the folders holding them. Liked Songs and the like stay. */
export function only(items, app = showing()) {
  if (!app) return items;
  const keep = new Set(items.filter((x) => x.kind === "playlist" && x.platforms?.includes(app)).map((x) => x.key));
  const byKey = new Map(items.map((x) => [x.key, x]));
  for (const key of [...keep]) {
    for (let f = byKey.get(key).parent, n = 0; f && n < 20; f = byKey.get(`folder:${f}`)?.parent, n++) keep.add(`folder:${f}`);
  }
  return items.filter((x) => (x.kind === "playlist" || x.kind === "folder" ? keep.has(x.key) : x.kind !== "saved" || app === "spotify"));
}

const counts = () => {
  const n = {};
  for (const p of store.summary.playlists ?? []) for (const a of p.platforms ?? []) n[a] = (n[a] ?? 0) + 1;
  return n;
};
export function fromMenu(anchor) {
  const n = counts(), app = designApp();
  openMenu(anchor, [
    { label: "Show playlists from" },
    { text: "Every app", checked: from === "", run: () => setFrom("") },
    ...(app ? [{ text: `The design's app (${NAMES[app]})`, checked: from === "design", run: () => setFrom("design") }] : []),
    { sep: true },
    ...Object.keys(NAMES).filter((k) => n[k]).map((k) => ({ text: `${nameOf(k)} (${n[k]})`, checked: from === k, run: () => setFrom(k) })),
    { sep: true },
    { text: "Bring in another app", icon: "i-import", run: () => (location.hash = "#/import") },
  ]);
}
export const fromChip = () => {
  const app = showing();
  return `<button class="chip chip-from" data-from aria-haspopup="menu" title="Show playlists from one app">${esc(app ? nameOf(app) : "All apps")}<svg aria-hidden="true"><use href="#i-chev-down"/></svg></button>`;
};
/** The same choice for the design menu. */
export function designRows() {
  const app = designApp();
  return app ? [{ sep: true }, { label: "Your Library shows" }, { text: "Playlists from every app", checked: !from, run: () => setFrom("") },
    { text: `Only ${NAMES[app]} playlists`, checked: showing() === app, run: () => setFrom("design") }] : [];
}

// ---------- the phone's design picker ----------
const mock = (t) => {
  const c = t.colors;
  return `<span class="mock" style="--a:${c.night};--b:${c.deep};--c:${c.star};--d:${c.beam}" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><u></u><em></em></span>`;
};
export function openLooks() {
  const box = openDialog("looks-sheet", "account looks");
  box.dataset.style = "sheet";
  const draw = () => {
    const now = look().theme, app = designApp();
    const item = (t) => `<button data-look-id="${esc(t.id)}" aria-pressed="${t.id === now}">${mock(t)}<b>${esc(t.name)}</b></button>`;
    box.innerHTML = `<div class="looks-head"><h2>How this phone looks</h2><button class="icon-btn" data-close aria-label="Close"><svg><use href="#i-x"/></svg></button></div>
      <div class="looks-row">${THEMES.map(item).join("")}</div>
      ${app ? `<h3>Your Library shows</h3><div class="chips flat"><button class="chip" data-set-from="" aria-pressed="${!from}">Every app</button><button class="chip" data-set-from="design" aria-pressed="${showing() === app}">Only ${esc(NAMES[app])}</button></div>` : ""}
      <h3>Lists</h3><div class="chips flat">${[["list", "List"], ["compact", "Compact"], ["grid", "Grid"]].map(([k, n]) => `<button class="chip" data-list-view="${k}" aria-pressed="${view() === k}">${n}</button>`).join("")}</div>
      <a class="ghost small" href="#/settings/customize">Colors, fonts and more</a>`;
    $(`[data-look-id="${CSS.escape(now)}"]`, box)?.scrollIntoView({ block: "nearest", inline: "center" });
  };
  box.onclick = (e) => {
    const b = e.target.closest("[data-look-id], [data-set-from], [data-list-view]");
    if (e.target === box || e.target.closest("a, [data-close]")) return box.close();
    if (!b) return;
    if (b.dataset.lookId) setLook({ theme: b.dataset.lookId, accent: "" });
    else if (b.dataset.setFrom !== undefined) setFrom(b.dataset.setFrom);
    else setView(b.dataset.listView);
    const at = $(".looks-row", box).scrollLeft;
    draw();
    $(".looks-row", box).scrollLeft = at;
  };
  box.showModal();
  draw();
}
let view = () => "list", setView = () => {};
export const listViews = (get, set) => { view = get; setView = set; };  // from library.js

// ---------- dates ----------
/** "Made Mar 3, 2019", or for apps that don't say, when its first song went in. */
export const madeWords = (p) => (p.since ? `${p.since_kind === "made" ? "Made" : "First song added"} ${day(p.since)}` : "");

export async function songDates(anchor, t, at) {
  const d = await attempt(() => api(`/api/platforms/dates?id=${encodeURIComponent(t.id)}`));
  if (!d) return;
  const rows = [
    ...(d.liked ? [`Liked ${day(d.liked)}`] : []),
    ...(d.plays ? [`First played in Pulsar ${day(d.first)}`, `Last played ${day(d.last)} (${plural(d.plays, "play")})`] : []),
  ];
  openMenu(anchor, [
    { label: t.full_title ?? t.title }, ...rows.map((text) => ({ label: text })),
    ...(d.playlists.length ? [{ sep: true }, { label: "In your playlists" }] : []),
    ...d.playlists.slice(0, 12).map((p) => ({ text: `${p.name}${p.added ? `, ${day(p.added)}` : ""} (${p.platform})`, run: () => (location.hash = `#/playlist/${p.id}`) })),
    ...(!rows.length && !d.playlists.length ? [{ label: "Not in your library and not played yet" }] : []),
  ], at);
}

// ---------- a copy in another app ----------
export function copyRows(p) {
  const row = (to) => {
    const c = p.copies?.[to], app = NAMES[to];
    if (p.platform === to) return [];
    if (!c) return [{ text: `Copy to ${app}`, icon: "i-share", run: () => copyOut(p, to) }];
    return [
      { text: `Update the copy on ${app}`, icon: "i-share", run: () => copyOut(p, to) },
      { text: `Open it on ${app}`, icon: "i-link", run: () => window.open(c.url, "_blank", "noopener") },
      { text: "Stop updating the copy", icon: "i-x", run: async () => {
        if (await attempt(() => api(`/api/platforms/copies/${p.id}/${to}`, { method: "DELETE" }))) { delete p.copies[to]; store.refreshLibrary(); toast(`Pulsar leaves the copy on ${app} alone from now on. It's still there.`); }
      } },
    ];
  };
  return [...row("spotify"), ...row("youtube"), ...(store.summary.tidal || p.copies?.tidal ? row("tidal") : []), { text: "Save as a file", icon: "i-down", run: () => { location.href = `/api/platforms/file/${p.id}`; } }];
}
async function copyOut(p, to) {
  const app = NAMES[to];
  let job = await attempt(() => post(`/api/platforms/copies/${p.id}/${to}`));
  if (!job) return;
  toast(`Copying ${p.name} to ${app}. New songs you add here go there too.`);
  while (job.status === "running") {
    await new Promise((r) => setTimeout(r, 1500));
    const r = await api(`/api/platforms/copies/${p.id}`).catch(() => null);
    if (!r) continue;
    p.copies = r.copies;
    job = r.jobs.find((j) => j.to === to) ?? job;
  }
  store.refreshLibrary();
  if (job.status === "failed") return toast(`Couldn't copy to ${app}: ${job.error}`);
  toast(`${p.name} is on ${app}: ${plural(job.added, "song")} added${job.missed_count ? `, ${job.missed_count} not found there` : ""}`);
}

// ---------- the timeline ----------
export async function timeline(main, alive, { play }) {
  const { years } = await api("/api/platforms/timeline");
  if (!alive()) return;
  years.forEach((y) => { store.absorb(y.first); store.absorb(y.notes); });
  const most = Math.max(1, ...years.map((y) => y.songs));
  const total = years.reduce((n, y) => n + y.songs, 0);
  main.innerHTML = `<div class="page timeline">
    <h1 class="page-title">Your timeline</h1>
    ${years.length ? `<p class="lede">${plural(total, "song")} over ${plural(years.length, "year")}. Each song counts once, on the earliest date any of your apps has for it.</p>
    <nav class="years" aria-label="Years">${[...years].reverse().map((y) => `<button data-year="${y.year}" title="${plural(y.songs, "song")}"><i style="height:${Math.max(6, Math.round((y.songs / most) * 100))}%"></i><span>${y.year}</span></button>`).join("")}</nav>
    ${years.map((y, i) => `<section id="y${y.year}">
      <h2>${y.year}<small>${plural(y.songs, "song")} found${y.playlists.length ? `, ${plural(y.playlists.length, "playlist")} made` : ""}</small></h2>
      ${y.artists.length ? `<p class="lede">Mostly ${y.artists.map(([a]) => `<b>${esc(a)}</b>`).join(", ")}${Object.keys(y.apps).length ? `. From ${Object.entries(y.apps).sort((a, b) => b[1] - a[1]).map(([a]) => esc(NAMES[a])).join(", ")}` : ""}</p>` : ""}
      ${y.first.length ? `<h3>First finds</h3><div class="finds">${y.first.map((t, j) => `<button data-find="${i}.${j}" aria-label="Play ${esc(t.title)}">${coverHTML(t.cover)}<b>${esc(t.title)}</b><small>${esc((t.artists ?? [])[0] ?? "")}</small><small>${esc(day(t.added_at))}</small></button>`).join("")}</div>` : ""}
      ${y.gigs.length ? `<h3>Concerts</h3><div class="gigs">${y.gigs.map(gigHTML).join("")}</div>` : ""}
      ${y.notes.length ? `<h3>Your notes</h3><ul class="year-notes">${y.notes.map((t, j) => `<li><button data-note="${i}.${j}" aria-label="Play ${esc(t.title)}">${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(t.note)}</small></span></button></li>`).join("")}</ul>` : ""}
      ${y.playlists.length ? `<h3>Playlists</h3><div class="finds">${y.playlists.map((p) => `<a href="#/playlist/${esc(p.id)}">${coverHTML(p.image ? [p.image] : p.covers)}<b>${esc(p.name)}</b><small>${esc(nameOf(p.platform))}</small><small>${esc(madeWords({ since: p.at, since_kind: p.kind }))}</small></a>`).join("")}</div>` : ""}
    </section>`).join("")}` : `<p class="empty" style="padding-left:0">Like some songs or <a href="#/import">bring in another app</a>, and your years in music show up here.</p>`}
  </div>`;
  main.onclick = (e) => {
    const y = e.target.closest("[data-year]"), f = e.target.closest("[data-find]"), n = e.target.closest("[data-note]");
    if (y) $(`#y${y.dataset.year}`, main).scrollIntoView({ behavior: "smooth", block: "start" });
    const g = e.target.closest("[data-gig]");
    if (g) showGig(years.flatMap((x) => x.gigs).find((x) => x.id === g.dataset.gig));
    if (n) { const [i, j] = n.dataset.note.split(".").map(Number); play([years[i].notes[j]], 0); }
    if (f) { const [i, j] = f.dataset.find.split(".").map(Number); play(years[i].first, j); }
  };
}

// ---------- the Import page's part ----------
const FILES = {
  applemusic: "On a Mac open Music, or on Windows open iTunes. Choose File, Library, Export Library, and pick the Library.xml it saves. It has every playlist and the date each song was added.",
  amazon: "Amazon Music has no export of its own. Sign in to a transfer site like TuneMyMusic, choose Amazon Music, and save to a CSV file.",
  tidal: "Connecting TIDAL above is quicker and keeps in sync. A CSV from a transfer site works too.",
  pandora: "Pandora has no export of its own. Sign in to a transfer site that reads Pandora, and save to a CSV file.",
  deezer: "If your profile is private, use a transfer site like TuneMyMusic and save to a CSV file.",
  spotify: "Open spotify.com/account/privacy, request Account data, and pick the zip Spotify emails you a few days later. Connecting Spotify is quicker and keeps in sync.",
  youtube: "Signing in above is quicker. A CSV from Google Takeout doesn't have song names, so it can't be used.",
  soundcloud: "Your public profile above is quicker. A CSV from a transfer site works too.",
};
export const importHTML = () => `
  <section class="block" id="apps-block" hidden><h2>Coming in by themselves</h2><div id="follows"></div></section>`;
export const fileHTML = () => `<p class="label">Which app is it from?</p>
  <div class="chips flat" id="file-app">${Object.keys(FILES).map((k, i) => `<button type="button" class="chip" data-app="${k}" aria-pressed="${!i}">${NAMES[k]}</button>`).join("")}</div>
  <p id="file-how">${esc(FILES.applemusic)}</p>`;

// ---------- TIDAL ----------
export const tidalHTML = () => `<section class="block" id="tidal-block"><h2>TIDAL</h2><div id="tidal"></div></section>`;
export async function wireTidal(main, alive, poll) {
  const el = $("#tidal", main), local = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
  let timer;
  const draw = async () => {
    clearTimeout(timer);
    const s = (await api("/api/platforms").catch(() => null))?.tidal;
    if (!s || !alive()) return;
    el.innerHTML = s.connected
      ? `<p>Connected as <b>${esc(s.user ?? "your account")}</b>. Your liked tracks and the playlists you made come in by themselves, with their dates. To send a playlist to TIDAL, open its ••• menu and choose Copy to TIDAL.</p>
        <div class="settings-row"><button class="pill" data-tidal="now">Look for new music now</button><button class="ghost" data-tidal="off">Disconnect</button></div>`
      : !local ? "<p>Connect TIDAL from the computer running Pulsar. After that it works everywhere.</p>"
      : `<p>Your liked tracks and playlists come in by themselves, and you can copy playlists to TIDAL. TIDAL asks for a free app of your own, which takes about two minutes once:</p>
        <ol class="howto"><li>Open <a href="https://developer.tidal.com/dashboard" target="_blank" rel="noopener">developer.tidal.com/dashboard</a>, sign in with your TIDAL account and create an app. Any name works.</li>
        <li>In the app's settings, add this redirect address: <button type="button" class="ghost small" data-tidal="copy">${esc(s.redirect_uri)}</button></li>
        <li>Turn on these scopes: user.read, collection.read, playlists.read, playlists.write, search.read.</li><li>Copy the Client ID and paste it here.</li></ol>
        <form class="inline-form"><input required placeholder="Client ID" aria-label="TIDAL Client ID" autocomplete="off" spellcheck="false" ${s.client_id_set ? 'value="" data-has' : ""}><button class="pill">Connect TIDAL</button></form>
        ${s.client_id_set ? `<div class="settings-row"><button class="ghost small" data-tidal="again">Use the Client ID from last time</button></div>` : ""}`;
    $("form", el)?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (await attempt(() => api("/api/tidal/client", { method: "PUT", body: { client_id: $("input", e.target).value.trim() } }))) connect();
    });
    el.redirect = s.redirect_uri;
  };
  const connect = async () => {
    if (!await attempt(() => post("/api/tidal/connect"))) return;
    toast("Finish signing in on TIDAL's page, in your browser");
    let tries = 0;
    const wait = async () => {
      if (!alive() || ++tries > 150) return;
      if ((await api("/api/platforms").catch(() => null))?.tidal?.connected) { toast("TIDAL is connected"); store.refreshLibrary(); poll(); return draw(); }
      timer = setTimeout(wait, 2000);
    };
    wait();
  };
  el.addEventListener("click", async (e) => {
    const k = e.target.closest("[data-tidal]")?.dataset.tidal;
    if (k === "copy") copyText(el.redirect, "Address copied");
    if (k === "again") connect();
    if (k === "now" && await attempt(() => post("/api/platforms/tidal/follow", {}))) { toast("Reading your TIDAL music…"); poll(); }
    if (k === "off" && await confirmBox("Disconnect TIDAL?", "The music that came in stays here. Pulsar stops looking for new songs, and stops updating your copies there.", "Disconnect") && await attempt(() => post("/api/tidal/disconnect"))) { store.refreshLibrary(); draw(); }
  });
  draw();
}

// ---------- music you buy ----------
export const boughtHTML = () => `<section class="block" id="bought-block"><h2>Bandcamp and other stores</h2>
  <p>Download what you bought, in FLAC for full quality, and it lands in your library by itself: covers, albums and all. On Bandcamp that's your Collection page, then Download under an album. Your downloads stay where they are; Pulsar keeps its own copy.</p>
  <label class="switch"><input type="checkbox" data-incoming>Add new music from my Downloads folder</label><p class="setting-sub" data-incoming-where></p>
  <p class="setting-sub">You can also drop the .zip anywhere on Pulsar.</p></section>`;
export async function wireBought(main, alive) {
  const box = $("[data-incoming]", main), where = $("[data-incoming-where]", main);
  const s = await api("/api/incoming").catch(() => null);
  if (!s || !alive()) return;
  const show = (x) => { box.checked = x.on; where.textContent = x.on ? `Watching ${x.folder} on the PC, from the moment you turned this on.` : ""; };
  show(s);
  box.addEventListener("change", async () => { const r = await attempt(() => api("/api/incoming", { method: "PUT", body: { on: box.checked } })); show(r ?? { ...s, on: !box.checked }); });
}
export function onIncoming(msg) {
  toast(msg.count > 1 ? `${msg.album || plural(msg.count, "song")} by ${msg.artist} is in your library` : `${msg.title} by ${msg.artist} is in your library`, { action: "Show", run: () => (location.hash = "#/local") });
  store.refreshLibrary();
}

// ---------- apps with no way out: Claude in Chrome reads them ----------
export const claudeHTML = () => `<section class="block" id="claude-block"><h2>Apps that won't let you out</h2>
  <p>Apple Music, Amazon Music and Pandora have no quick way to export. If you use Claude in Chrome, it can read them for you: it works in your own browser, where you're already signed in, and Pulsar never sees that account.</p>
  <div class="chips flat">${Object.entries(READABLE).slice(0, 3).map(([k, [n]], i) => `<button type="button" class="chip" data-claude="${k}" aria-pressed="${!i}">${n}</button>`).join("")}</div>
  <ol class="howto"><li><button type="button" class="ghost small" data-claude-copy>Copy the instructions</button> and paste them into Claude in Chrome.</li><li>Paste what it answers here. Do the same for every part.</li></ol>
  <textarea data-claude-text rows="4" placeholder='{"platform": "applemusic", ...}' aria-label="What Claude answered" spellcheck="false"></textarea>
  <div class="settings-row"><button type="button" class="pill" data-claude-go>Bring it in</button></div></section>`;
export function wireClaude(main, upload) {
  const el = $("#claude-block", main), text = $("[data-claude-text]", el);
  let app = "applemusic";
  el.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (b?.dataset.claude) { app = b.dataset.claude; $$("[data-claude]", el).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); }
    if (b?.dataset.claudeCopy !== undefined) copyText(claudePrompt(app), "Copied. Paste it into Claude in Chrome.");
    if (b?.dataset.claudeGo !== undefined) {
      const d = readAnswer(text.value);
      if (!d) return toast(text.value.trim() ? "There's no complete list in there. Copy the whole answer, from the first { to the last }." : "Paste Claude's answer first");
      d.platform = READABLE[d.platform] ? d.platform : app;
      await upload([new File([JSON.stringify(d)], `pulsar-${d.platform}.json`, { type: "application/json" })]);
      text.value = "";
    }
  });
}
let fileApp = "applemusic";
export const pickedApp = () => fileApp;

export async function wireImport(main, alive, poll) {
  fileApp = "applemusic";
  $("#file-app", main).addEventListener("click", (e) => {
    const b = e.target.closest("[data-app]");
    if (!b) return;
    fileApp = b.dataset.app;
    $$("#file-app button", main).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    $("#file-how", main).textContent = FILES[fileApp];
  });
  const draw = async () => {
    const s = await api("/api/platforms").catch(() => null);
    if (!s || !alive()) return;
    const rows = Object.entries(s.follow);
    $("#apps-block", main).hidden = !rows.length;
    $("#follows", main).innerHTML = `<p>Pulsar looks for new songs and playlists every six hours. It only adds: nothing you changed or removed here comes back.</p>`
      + rows.map(([k, v]) => `<div class="settings-row"><b>${esc(NAMES[k])}</b><span>${esc(v.who || "Your library")}</span><button class="ghost small" data-stop="${esc(k)}">Stop</button></div>`).join("");
  };
  $("#follows", main).addEventListener("click", async (e) => {
    const b = e.target.closest("[data-stop]");
    if (b && await attempt(() => api(`/api/platforms/${b.dataset.stop}/follow`, { method: "DELETE" }))) { toast("Stopped. What came in stays."); draw(); }
  });
  draw();
  return async (app, who = "") => {
    const r = await attempt(() => post(`/api/platforms/${app}/follow`, { who }));
    if (r) { toast(`Reading your ${NAMES[app]} music…`); poll(); draw(); }
    return r;
  };
}
