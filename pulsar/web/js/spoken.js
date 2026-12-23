// Podcasts and audiobooks: their pages, the skip buttons, chapters and bookmarks.
// (pulsar/podcasts.py, pulsar/books.py)

import { api, post } from "./api.js";
import { $, $$, attempt, clock, confirmBox, copyText, coverHTML, esc, openDialog, openMenu, plural, toast } from "./ui.js";
import * as store from "./store.js";

let ctx;  // { state, position, play, go, menu }
export const init = (c) => { ctx = c; };
export const isSpoken = (t) => !!t?.spoken;
export const BACK = 15, FORWARD = 30;

/** 1 hr 5 min, 42 min. */
export function lengthWords(sec) {
  const m = Math.max(1, Math.round((sec || 0) / 60)), h = Math.floor(m / 60);
  return h ? `${h} hr${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`;
}
export function dayWords(at, now = Date.now()) {
  if (!at) return "";
  const d = new Date(at * 1000), days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5);
  return days <= 0 ? "Today" : days === 1 ? "Yesterday" : days < 7 ? d.toLocaleDateString(undefined, { weekday: "long" })
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric", ...(d.getFullYear() === new Date(now).getFullYear() ? {} : { year: "numeric" }) });
}
const icon = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;
const bar = (part) => `<i class="ep-bar"><i style="width:${Math.min(100, part * 100).toFixed(1)}%"></i></i>`;
const tabs = (on) => `<div class="chips flat spoken-tabs"><a class="chip" href="#/podcasts" ${on === "podcasts" ? 'aria-current="page"' : ""}>Podcasts</a><a class="chip" href="#/books" ${on === "books" ? 'aria-current="page"' : ""}>Audiobooks</a></div>`;
const tileHTML = (href, cover, title, sub, extra = "") => `<a class="card spoken-card" href="${href}">${coverHTML(cover)}<b>${esc(title)}</b><small>${esc(sub)}</small>${extra}</a>`;

// ---------- episodes ----------
function episodeHTML(e, i, withShow) {
  const t = e.track, left = (t.duration || 0) - (e.position || 0);
  const when = [dayWords(e.at), e.heard ? "Played" : t.duration ? (e.position ? `${lengthWords(left)} left` : lengthWords(t.duration)) : ""].filter(Boolean).join(" · ");
  return `<li class="ep${e.heard ? " heard" : ""}" data-ep="${i}">${coverHTML(t.cover)}
    <div class="ep-text">${withShow ? `<a class="ep-show" href="#/podcast/${esc(e.podcast)}">${esc(e.show)}</a>` : ""}<button class="ep-title" data-do="notes">${esc(t.title)}</button>
      <p class="ep-about">${esc(e.about.replace(/\s+/g, " ").slice(0, 280))}</p>
      <div class="ep-foot"><button class="icon-btn ep-play" data-do="play" aria-label="Play ${esc(t.title)}">${icon("i-play")}</button><span>${esc(when)}</span>${e.position && t.duration && !e.heard ? bar(e.position / t.duration) : ""}
        <span class="ep-tools"><button class="icon-btn" data-do="queue" aria-label="Add to queue" title="Add to queue">${icon("i-plus")}</button><button class="icon-btn${store.saved.has(t.id) ? " on" : ""}" data-do="save" aria-label="${store.saved.has(t.id) ? "Remove download" : "Download"}" title="${store.saved.has(t.id) ? "Remove download" : "Download"}">${icon(store.saved.has(t.id) ? "i-down-done" : "i-down")}</button><button class="icon-btn" data-do="more" aria-label="More options" aria-haspopup="menu">${icon("i-more")}</button></span></div></div></li>`;
}
const LINKS = /(https?:\/\/[^\s<>"']+[^\s<>"'.,;:!?)\]])|\b((?:\d{1,2}:)?\d{1,2}:\d{2})\b/g;
const secondsOf = (s) => s.split(":").reduce((n, x) => n * 60 + Number(x), 0);
/** Show notes with working links, and times you can tap. */
export function notesHTML(text, duration = 0) {
  let out = "", at = 0;
  for (const m of text.matchAll(LINKS)) {
    const s = m[2] ? secondsOf(m[2]) : 0;
    out += esc(text.slice(at, m.index)) + (m[1] ? `<a href="${esc(m[1])}" target="_blank" rel="noopener noreferrer">${esc(m[1])}</a>` : !duration || s < duration ? `<button type="button" class="note-time" data-at="${s}">${m[2]}</button>` : m[2]);
    at = m.index + m[0].length;
  }
  return out + esc(text.slice(at));
}
function notes(e, run) {
  const d = openDialog("notes-dialog", "notes-dialog");
  d.innerHTML = `<form method="dialog"><h2>${esc(e.track.title)}</h2><p>${esc([e.show, dayWords(e.at), e.track.duration ? lengthWords(e.track.duration) : ""].filter(Boolean).join(" · "))}</p>
    <div class="notes">${notesHTML(e.about || "This episode came without show notes.", e.track.duration)}</div><div class="dialog-actions"><button class="ghost">Close</button><button type="button" class="pill" data-play>Play</button></div></form>`;
  $("[data-play]", d).addEventListener("click", () => { d.close(); run(); });
  $$("[data-at]", d).forEach((b) => b.addEventListener("click", () => { d.close(); from(e.track, Number(b.dataset.at), run); }));
  d.showModal();
}
/** Go to a spot: jump when it's already playing, else start there. */
const from = (t, at, run) => (ctx.state()?.current?.id === t.id ? attempt(() => post("/api/player/seek", { value: at })) : run(at));

async function setHeard(e, on) {
  if (await attempt(() => api(`/api/episodes/${encodeURIComponent(e.id)}`, { method: "PUT", body: { heard: on } }))) ctx.go();
}
function wireEpisodes(el, eps, { along = false, href, title } = {}) {
  store.absorb(eps.map((e) => e.track));
  // On a show's page the newer episodes follow, oldest first.
  const run = (i) => (at) => { const list = along ? [eps[i], ...eps.slice(0, i).reverse().filter((e) => !e.heard)] : [eps[i]]; return ctx.play(list.map((e) => e.track), 0, { at, source: { href: href ?? `#/podcast/${eps[i].podcast}`, title: title ?? eps[i].show, kind: "Podcast" } }); };
  el.addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-do]"), li = ev.target.closest("[data-ep]");
    if (!b || !li) return;
    const i = Number(li.dataset.ep), e = eps[i], t = e.track, saved = store.saved.has(t.id);
    if (b.dataset.do === "play") run(i)();
    else if (b.dataset.do === "notes") notes(e, run(i));
    else if (b.dataset.do === "queue") { if (await attempt(() => post("/api/player/queue", { tracks: [store.clean(t)] }))) toast(`${t.title} is in the queue`); }
    else if (b.dataset.do === "save") (saved ? store.removeDownload(t) : store.download([t]));
    else openMenu(b, [
      { text: "Show notes", icon: "i-info", run: () => notes(e, run(i)) },
      { text: "Play next", icon: "i-next", run: async () => { if (await attempt(() => post("/api/player/next-up", { tracks: [store.clean(t)] }))) toast(`${t.title} plays next`); } },
      { text: "Add to playlist", icon: "i-library", sub: () => store.playlistMenu([t]) },
      { text: e.heard ? "Mark as not played" : "Mark as played", icon: "i-check", run: () => setHeard(e, !e.heard) },
      ...(e.position && !e.heard ? [{ text: "Start over", icon: "i-prev", run: () => run(i)(0) }] : []),
    ]);
  });
}

// ---------- podcasts ----------
export async function podcasts(main, alive) {
  const d = await api("/api/podcasts");
  if (!alive()) return;
  main.innerHTML = `<div class="page spoken">${tabs("podcasts")}<h1 class="page-title">Podcasts</h1>
    <form class="find-row" role="search"><input type="search" name="q" placeholder="Search podcasts, or paste an RSS link" aria-label="Search podcasts, or paste an RSS link" autocomplete="off" maxlength="1000"><button class="pill">Search</button><button type="button" class="icon-btn" data-more aria-label="More options" aria-haspopup="menu">${icon("i-more")}</button></form>
    <div data-found></div><div data-mine>
    ${d.going.length ? `<h2 class="shelf-title">Keep listening</h2><ol class="eps" data-going>${d.going.map((e, i) => episodeHTML(e, i, true)).join("")}</ol>` : ""}
    ${d.shows.length ? `<h2 class="shelf-title">Your shows</h2><div class="grid-cards">${d.shows.map((s) => tileHTML(`#/podcast/${s.id}`, s.cover, s.title, s.error ? "Its feed isn't answering" : s.last ? `Newest: ${dayWords(s.last)}` : s.author)).join("")}</div>` : `<p class="empty" style="padding-left:0">Search for a show and follow it. New episodes land here by themselves, and nothing needs an account. Coming from another app? Export your shows there as an OPML file, then choose Bring shows from another app in the ••• menu.</p>`}
    ${d.new.length ? `<h2 class="shelf-title">New episodes</h2><ol class="eps" data-new>${d.new.map((e, i) => episodeHTML(e, i, true)).join("")}</ol>` : ""}</div></div>`;
  for (const k of ["going", "new"]) if (d[k].length) wireEpisodes($(`[data-${k}]`, main), d[k]);
  const form = $("form", main), found = $("[data-found]", main), mine = $("[data-mine]", main);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = form.q.value.trim(), b = $(".pill", form);
    if (!q) return;
    b.disabled = true;
    try {
      if (/^(https?|feed|itpc|pcast):|^[\w-]+(\.[\w-]+)+\//i.test(q)) return await open(q);
      const r = await attempt(() => api(`/api/podcasts/search?q=${encodeURIComponent(q)}`));
      if (!r || !alive()) return;
      mine.hidden = true;
      found.innerHTML = `<h2 class="shelf-title">Shows</h2>${r.shows.length ? `<div class="grid-cards">${r.shows.map((s, i) => `<button class="card spoken-card" data-show="${i}">${coverHTML(s.cover)}<b>${esc(s.title)}</b><small>${esc(s.followed ? "You follow this" : s.author)}</small></button>`).join("")}</div>` : `<p class="empty" style="padding-left:0">No shows called that. A show's RSS link works too.</p>`}`;
      $$("[data-show]", found).forEach((x) => x.addEventListener("click", async () => { x.classList.add("busy"); await open(r.shows[x.dataset.show].url); x.classList.remove("busy"); }));
    } finally { b.disabled = false; }
  });
  form.q.addEventListener("input", () => { if (!form.q.value) { found.innerHTML = ""; mine.hidden = false; } });
  $("[data-more]", main).addEventListener("click", (e) => openMenu(e.currentTarget, [{ text: "Bring shows from another app", icon: "i-import", run: bring }]));
}
async function open(url) {
  const r = await attempt(() => post("/api/podcasts", { url }));
  if (r) location.hash = `#/podcast/${r.id}`;
}
function bring() {
  const f = Object.assign(document.createElement("input"), { type: "file", accept: ".opml,.xml,text/xml" });
  f.addEventListener("change", async () => {
    if (!f.files[0]) return;
    toast("Following your shows. This takes a moment.");
    const text = await f.files[0].text(), r = await attempt(() => post("/api/podcasts/file", { text }));
    if (!r) return;
    toast(`You follow ${plural(r.added, "show")} from that file${r.missed.length ? `. ${plural(r.missed.length, "feed")} didn't answer.` : ""}`);
    store.refreshLibrary(); ctx.go();
  });
  f.click();
}
export async function podcast(main, id, alive) {
  const s = await api(`/api/podcasts/${encodeURIComponent(id)}`);
  if (!alive()) return;
  main.innerHTML = `<header class="hero">${coverHTML(s.cover)}<div class="hero-text"><p class="hero-kind">Podcast</p><h1>${esc(s.title)}</h1><p class="hero-meta">${esc([s.author, plural(s.episodes.length, "episode")].filter(Boolean).join(" · "))}</p></div></header>
    <div class="page spoken"><div class="spoken-acts"><button class="${s.followed ? "ghost" : "pill"}" data-follow aria-pressed="${s.followed}">${s.followed ? "Following" : "Follow"}</button><button class="icon-btn" data-more aria-label="More options" aria-haspopup="menu">${icon("i-more")}</button></div>
    ${s.error ? `<p class="setting-sub">${esc(s.error)}. These are the episodes from last time.</p>` : ""}
    ${s.about ? `<details class="spoken-about"><summary>${esc(s.about.split("\n")[0].slice(0, 160))}</summary><div class="notes">${notesHTML(s.about, 1)}</div></details>` : ""}
    <div class="find-row"><input type="search" data-filter placeholder="Find an episode" aria-label="Find an episode"><label class="switch"><input type="checkbox" data-unheard>Only what you haven't played</label></div>
    <ol class="eps"></ol><button class="ghost" data-rest hidden>Show more</button></div>`;
  const ol = $(".eps", main), filter = $("[data-filter]", main), only = $("[data-unheard]", main), rest = $("[data-rest]", main);
  let most = 50;
  const draw = () => {
    const q = filter.value.trim().toLowerCase();
    const list = s.episodes.map((e, i) => [e, i]).filter(([e]) => (!only.checked || !e.heard) && (!q || `${e.track.title} ${e.about}`.toLowerCase().includes(q)));
    ol.innerHTML = list.slice(0, most).map(([e, i]) => episodeHTML(e, i, false)).join("") || `<p class="empty" style="padding-left:0">No episodes like that.</p>`;
    rest.hidden = list.length <= most;
  };
  wireEpisodes(ol, s.episodes, { along: true, href: `#/podcast/${s.id}`, title: s.title });
  draw();
  filter.addEventListener("input", draw); only.addEventListener("change", draw);
  rest.addEventListener("click", () => { most += 100; draw(); });
  $("[data-follow]", main).addEventListener("click", async () => {
    if (await attempt(() => api(`/api/podcasts/${s.id}`, { method: "PUT", body: { follow: !s.followed } }))) { toast(s.followed ? `You don't follow ${s.title} anymore` : `You follow ${s.title}. New episodes show up in Podcasts.`); store.refreshLibrary(); ctx.go(); }
  });
  $("[data-more]", main).addEventListener("click", (e) => openMenu(e.currentTarget, [
    { text: "Look for new episodes", icon: "i-update", run: async () => { const r = await attempt(() => post(`/api/podcasts/${s.id}/refresh`)); if (r) { toast(r.new ? plural(r.new, "new episode") : "Nothing new"); ctx.go(); } } },
    { text: "Copy RSS link", icon: "i-link", run: () => copyText(s.url, "RSS link copied") },
    ...(s.site ? [{ text: "Open the show's website", icon: "i-compass", run: () => window.open(s.site, "_blank", "noopener") }] : []),
  ]));
}

// ---------- audiobooks ----------
export async function books(main, alive) {
  const { books: list } = await api("/api/books");
  if (!alive()) return;
  main.innerHTML = `<div class="page spoken">${tabs("books")}<h1 class="page-title">Audiobooks</h1>${list.length ? `<div class="grid-cards">${list.map((b) => tileHTML(`#/book/${b.id}`, b.cover, b.title, b.authors.join(", "), `<small>${b.done ? "Finished" : b.on ? `${lengthWords(b.duration - b.heard)} left` : lengthWords(b.duration)}</small>${b.heard && !b.done ? bar(b.heard / b.duration) : ""}`)).join("")}</div>`
    : `<p class="empty" style="padding-left:0">Your own audiobook files show up here: every .m4b file, and everything in a folder called Audiobooks inside your music folders. For any other file, open its ••• menu and choose This is an audiobook.</p>`}</div>`;
}
export async function book(main, id, alive) {
  const b = await api(`/api/books/${encodeURIComponent(id)}`);
  if (!alive()) return;
  const run = (i, at) => ctx.play(b.tracks, i, { at, source: { href: `#/book/${b.id}`, title: b.title, kind: "Audiobook" } });
  const now = () => { const c = ctx.state()?.current?.id, i = b.tracks.findIndex((t) => t.id === c); return i >= 0 ? { i, position: ctx.position() } : b.on; };
  const go = (i, at) => from(b.tracks[i], at, () => run(i, at));
  const on = now(), current = on ? b.parts.findLastIndex((p) => p.i < on.i || (p.i === on.i && p.start <= on.position + 0.5)) : -1;
  main.innerHTML = `<header class="hero">${coverHTML(b.cover)}<div class="hero-text"><p class="hero-kind">Audiobook</p><h1>${esc(b.title)}</h1><p class="hero-meta">${esc([b.authors.join(", "), lengthWords(b.duration), b.done ? "Finished" : b.heard ? `${lengthWords(b.duration - b.heard)} left` : ""].filter(Boolean).join(" · "))}</p>${b.heard && !b.done ? bar(b.heard / b.duration) : ""}</div></header>
    <div class="page spoken"><div class="spoken-acts"><button class="pill" data-go>${b.on ? "Keep listening" : b.done ? "Listen again" : "Start listening"}</button><button class="icon-btn" data-more aria-label="More options" aria-haspopup="menu">${icon("i-more")}</button></div>
    ${b.marks.length ? `<h2 class="shelf-title">Bookmarks</h2><ol class="parts">${b.marks.map((m, i) => `<li><button data-mark="${i}">${icon("i-pin")}<span>${esc(m.note || `Bookmark ${i + 1}`)}</span><small>${b.tracks.length > 1 ? `${esc(b.tracks[m.i].title)}, ` : ""}${clock(m.position)}</small></button><button class="icon-btn" data-drop="${esc(m.id)}" aria-label="Remove this bookmark">${icon("i-x")}</button></li>`).join("")}</ol>` : ""}
    <h2 class="shelf-title">${b.parts.length === 1 ? "Listen" : plural(b.parts.length, "chapter")}</h2><ol class="parts">${b.parts.map((p, i) => `<li${i === current ? ' class="on" aria-current="true"' : ""}><button data-part="${i}"><b>${i + 1}</b><span>${esc(p.title)}</span><small>${p.duration ? lengthWords(p.duration) : ""}</small></button></li>`).join("")}</ol></div>`;
  $("[data-go]", main).addEventListener("click", () => (b.on ? run(b.on.i, b.on.position) : run(0, 0)));
  $$("[data-part]", main).forEach((x) => x.addEventListener("click", () => { const p = b.parts[x.dataset.part]; go(p.i, p.start); }));
  $$("[data-mark]", main).forEach((x) => x.addEventListener("click", () => { const m = b.marks[x.dataset.mark]; go(m.i, m.position); }));
  $$("[data-drop]", main).forEach((x) => x.addEventListener("click", async () => { if (await attempt(() => api(`/api/bookmarks/${x.dataset.drop}`, { method: "DELETE" }))) { forget(); ctx.go(); } }));
  $("[data-more]", main).addEventListener("click", (e) => openMenu(e.currentTarget, [
    ...(b.on || b.done ? [{ text: "Forget where I was", icon: "i-prev", run: async () => { if (await attempt(() => api(`/api/books/${b.id}/spot`, { method: "DELETE" }))) ctx.go(); } }] : []),
    { text: "This is music, not an audiobook", icon: "i-note", run: async () => {
      if (await confirmBox(`Move ${b.title} to Local files?`, "Everything in its folder counts as music from then on. You can change it back from a song's ••• menu.", "Move it") && await isBook(b.tracks[0], false)) location.hash = "#/local";
    } }]));
}
async function isBook(t, yes) {
  const r = await attempt(() => api("/api/books", { method: "PUT", body: { track: t.id, yes } }));
  if (r) await store.refreshLibrary();
  return r;
}

// ---------- in menus ----------
/** A song's own ••• row: its folder is an audiobook. */
export const bookRow = (t) => (t.source === "local" && !t.spoken ? [{ text: "This is an audiobook", icon: "i-library", run: async () => {
  if (await confirmBox("Is this an audiobook?", "Everything in this file's folder moves to Audiobooks. It remembers where you stopped, and stays out of your stats and mixes.", "Yes, move it") && await isBook(t, true)) location.hash = "#/books";
} }] : []);
/** The ••• menu of an episode or a book, wherever it shows up. */
export function trackRows(t) {
  return [
    { text: t.source === "podcast" ? "Go to the show" : "Go to the book", icon: "i-list", run: async () => { const r = await attempt(() => api(`/api/spoken/${encodeURIComponent(t.id)}`)); if (r?.page) location.hash = r.page; } },
    ...(ctx.state()?.current?.id === t.id ? playerRows() : [])];
}

// ---------- the player ----------
let about = { id: null, chapters: [], marks: [] };
const forget = () => { about = { id: null, chapters: [], marks: [] }; drawn = ""; tick(); };
const seek = (v) => attempt(() => post("/api/player/seek", { value: v }));
export function skip(by) {
  const s = ctx.state();
  if (!s?.current) return;
  return seek(Math.min(Math.max(0, ctx.position() + by), Math.max(0, (s.current.duration || Infinity) - 1)));
}
export const chapterAt = (chapters, at) => chapters.findLastIndex((c) => c.start <= at + 0.3);
/** Seconds of listening until this chapter ends, for the sleep timer. */
export function chapterLeft() {
  const s = ctx.state(), c = about.id === s?.current?.id ? about.chapters[chapterAt(about.chapters, ctx.position())] : null;
  return c ? Math.max(1, (c.end - ctx.position()) / (s.speed || 1)) : null;
}
export async function bookmark() {
  const t = ctx.state()?.current, position = ctx.position();
  if (!t) return;
  const m = await attempt(() => post("/api/bookmarks", { track: t.id, position }));
  if (!m) return;
  if (about.id === t.id) about.marks = [...about.marks, m].sort((a, b) => a.position - b.position);
  drawn = ""; tick();
  toast(`Bookmarked ${clock(position)}`);
}
function playerRows() {
  const at = ctx.position(), i = chapterAt(about.chapters, at);
  return [
    ...(about.chapters.length ? [{ text: "Chapters", icon: "i-list", sub: () => about.chapters.map((c, n) => ({ text: `${clock(c.start)}  ${c.title}`, checked: n === i, run: () => seek(c.start) })) }] : []),
    { text: "Bookmark this spot", icon: "i-pin", run: bookmark },
    ...(about.marks.length ? [{ text: "Bookmarks", icon: "i-pin", sub: () => about.marks.map((m) => ({ text: `${clock(m.position)}${m.note ? `  ${m.note}` : ""}`, run: () => seek(m.position) })) }] : [])];
}
export const menuRows = (t) => (t?.spoken && about.id === t.id ? [...playerRows(), { sep: true }] : []);

let drawn = "";
/** Which chapter you're in, under the title. Runs a few times a second while something plays. */
export function tick() {
  const t = ctx?.state()?.current, el = $("#np-spoken");
  if (!el || !t?.spoken || about.id !== t.id) return;
  const i = chapterAt(about.chapters, ctx.position()), key = `${t.id} ${i} ${about.marks.length}`;
  if (key === drawn) return;
  drawn = key;
  el.innerHTML = `${about.chapters.length ? `<button class="ghost small np-chapter" data-chapters aria-haspopup="menu">${icon("i-list")}<span>${esc(about.chapters[Math.max(0, i)].title)}</span></button>` : ""}<button class="ghost small" data-bookmark>${icon("i-pin")}Bookmark</button>${about.marks.length ? `<button class="ghost small" data-marks aria-haspopup="menu">${plural(about.marks.length, "bookmark")}</button>` : ""}`;
}
globalThis.document?.querySelector?.("#np-spoken")?.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.bookmark !== undefined) return bookmark();
  openMenu(b, playerRows().find((r) => r.sub && r.text === (b.dataset.chapters !== undefined ? "Chapters" : "Bookmarks")).sub());
});
/** Another song or episode: swap the buttons, and get its chapters. */
export async function draw(t) {
  const on = !!t?.spoken, el = $("#np-spoken");
  $(".app")?.toggleAttribute("data-spoken", on);
  for (const [ctl, plainIcon, name, icn, words] of [["prev", "i-prev", "Previous", "i-back15", "Back 15 seconds"], ["next", "i-next", "Next", "i-fwd30", "Forward 30 seconds"]])
    $$(`[data-ctl="${ctl}"]`).forEach((b) => { const u = $("use", b); if (u) { u.setAttribute("href", `#${on ? icn : plainIcon}`); b.setAttribute("aria-label", on ? words : name); } });
  if (el) el.hidden = !on;
  if (!on) { about = { id: null, chapters: [], marks: [] }; return; }
  if (about.id === t.id) return;
  if (el) el.innerHTML = "";
  drawn = "";
  about = { id: null, chapters: [], marks: [] };
  try {
    const r = await api(`/api/spoken/${encodeURIComponent(t.id)}`);
    if (ctx.state()?.current?.id !== t.id) return;
    about = { id: t.id, chapters: r.chapters, marks: r.marks };
    tick();
  } catch { /* no chapters then */ }
}
export function onEvent(msg) {
  toast(msg.count > 1 ? `${plural(msg.count, "new episode")}, ${msg.show} and more` : `New from ${msg.show}: ${msg.title}`, { action: "Show", run: () => { location.hash = msg.count > 1 ? "#/podcasts" : `#/podcast/${msg.id}`; } });
  if (location.hash === "#/podcasts") ctx.go();
}
