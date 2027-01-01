// Going through your library (songs in no playlist, what you always skip, second chances, resting songs,
// merging, splitting, pasted lists, time capsules), other ways to play it (albums in a row, the kitchen
// timer, deep cuts), and what Home says about today.

import { api, post, getToken } from "./api.js";
import * as store from "./store.js";
import { $, $$, artists, ask, attempt, coverHTML, esc, openDialog, plural, toast, undoToast } from "./ui.js";

let ctx, TrackList, page;
export const init = (k) => { ({ ctx, TrackList, page } = k); };
const day = (s) => new Date(s * 1000).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" });
const hour = (d) => d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
const closer = `<div class="dialog-actions"><button type="button" class="ghost" data-close>Cancel</button>`;

/** A dialog with a form: send(form, dialog) returns true when it's done. */
function form(id, html, send) {
  const d = openDialog(id, "sift-dialog");
  d.innerHTML = `<form method="dialog">${html}</form>`;
  d.onclick = (e) => { if (e.target.closest("[data-close]") || e.target === d) d.close(); };
  $("form", d).onsubmit = async (e) => {
    e.preventDefault();
    const b = $("[type=submit]", d);
    b.disabled = true;
    if (await send($("form", d), d)) d.close();
    b.disabled = false;
  };
  if (!d.open) d.showModal();
  return d;
}

// ---------- when does this end? ----------
/** The seconds of music left, or null when it doesn't end by itself. asleep: seconds until the sleep timer stops it. */
export function left(s, position, asleep = null) {
  if (!s?.current || s.current.live) return null;
  // Where a song starts and ends when it's trimmed. Pulsar says so for this song and the next one.
  const trims = { [s.auto_next?.id]: s.auto_next?.trim, [s.current.id]: s.trim }, speed = s.speed || 1;
  const end = (t) => trims[t.id]?.end ?? t.duration ?? 0, length = (t) => Math.max(0, end(t) - (trims[t.id]?.start ?? 0));
  let sum = Math.max(0, end(s.current) - position);
  if (s.sleep?.end_of_song) return end(s.current) ? sum / speed : null;
  if (s.repeat !== "off") return asleep;
  if (s.once) sum += length(s.current);
  for (const t of s.queue.slice(s.index + 1)) { if (!length(t)) return asleep; sum += Math.max(0, length(t) - (s.crossfade || 0)); }
  return Math.min(sum / speed, asleep ?? Infinity);
}
export function endWords(s, position, now = new Date(), asleep = null) {
  const secs = left(s, position, asleep);
  if (secs === null) return "";
  const m = Math.max(1, Math.round(secs / 60)), h = Math.floor(m / 60);
  const long = h ? `${h} hr${m % 60 ? ` ${m % 60} min` : ""}` : plural(m, "minute");
  const ends = new Date(now.getTime() + secs * 1000);
  const far = ends.toDateString() !== now.toDateString() && secs > 43200;
  return `${long} left${s.playing ? `, ends ${far ? `${ends.toLocaleDateString(undefined, { weekday: "long" })} ` : ""}at ${hour(ends)}` : ""}`;
}

// ---------- one song ----------
export const songRows = (t, s) => (t.spoken ? [] : [
  ...(s?.current?.id === t.id ? [{ text: s.once ? "Don't play it again" : "Play it once more", icon: "i-repeat", run: () => once(!s.once) }] : []),
  t.resting ? { text: "Bring it back from resting", icon: "i-moon", run: () => wake(t) } : { text: "Rest it for a month", icon: "i-moon", run: () => rest(t) },
]);
export async function once(on = true) {
  if (await attempt(() => post("/api/player/once", { on }))) toast(on ? "This song plays once more, then the queue goes on" : "It won't play again");
}
async function rest(t) {
  const r = await attempt(() => post("/api/rest", { track: store.clean(t) }));
  if (!r) return;
  t.resting = r.until;
  toast(`${t.title} rests until ${day(r.until)}. It only plays if you pick it.`, { action: "Undo", run: () => wake(t) });
}
async function wake(t) {
  await attempt(() => api(`/api/rest/${encodeURIComponent(t.id)}`, { method: "DELETE", body: store.clean(t) }));
  delete t.resting;
  toast(`${t.title} is back`);
}

// ---------- lists Pulsar puts together ----------
const PICKS = {
  unsorted: ["Songs in no playlist", "You liked these and never put them anywhere, oldest first. Pick a few with Ctrl or Shift and click, or hold one on a phone, then add them to a playlist.", "Every song you like is in a playlist. Impressive."],
  skipped: ["What you always skip", "You keep these in a playlist or your likes, and the last three times or more you cut them short.", "Nothing here. You let the songs you keep play."],
  second: ["Second chances", "You skipped these in the first ten seconds, months ago, and never heard them. Maybe it was the wrong day.", "Nothing yet. Songs you skip right away come back here after two months."],
  resting: ["Resting songs", "They stay out of shuffle, radio and mixes until their day comes. Pick one yourself and it still plays.", "No songs are resting. Killed one by overplaying it? Its menu has Rest it for a month."],
};
export async function picks(main, kind, alive) {
  const [title, says, empty] = PICKS[kind] ?? PICKS.unsorted;
  const { tracks } = await api(`/api/picks/${kind in PICKS ? kind : "unsorted"}`);
  if (!alive()) return;
  store.absorb(tracks);
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/tidy">Tidy up</a><h1 class="page-title">${title}</h1>${tracks.length ? `<p class="lede">${says}</p>` : ""}
    ${kind === "skipped" && tracks.some((t) => t.lists.length) ? `<div class="marks-act"><button class="pill" data-clear>Take them out of my playlists</button></div>` : ""}</div>
    ${tracks.length ? page.actionsHTML({ download: false }) : ""}<div id="list"></div>`;
  new TrackList($("#list", main), tracks, { empty, added: kind === "unsorted" });
  page.wireActions(main, () => tracks);
  $("[data-clear]", main)?.addEventListener("click", async () => {
    const r = await attempt(() => post("/api/picks/skipped/clear", { ids: tracks.filter((t) => t.lists.length).map((t) => t.id) }));
    if (!r) return;
    const again = () => { store.refreshLibrary(); ctx.go(); };
    again();
    undoToast(`Took ${plural(r.removed, "song")} out of your playlists. Liked Songs stays as it is.`, r.undo, again);
  });
}

export async function deep(main, id, alive) {
  main.innerHTML = `<div class="page look"><h1 class="page-title">Deep cuts</h1><p class="empty"><span class="spinner" aria-hidden="true"></span> Going through every album…</p></div>`;
  const a = await api(`/api/deep/${encodeURIComponent(id)}`);
  if (!alive()) return;
  store.absorb(a.tracks);
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/artist/${esc(id)}">${esc(a.name)}</a><h1 class="page-title">${esc(a.name)}: deep cuts</h1>
    ${a.tracks.length ? `<p class="lede">Songs from the albums and singles that never made it to Popular.</p>` : ""}</div>${a.tracks.length ? page.actionsHTML({ download: false }) : ""}<div id="list"></div>`;
  new TrackList($("#list", main), a.tracks, { empty: "Every song they have is a popular one." });
  page.wireActions(main, () => a.tracks);
}

// ---------- albums in a row ----------
export async function albums(artist_id = null) {
  toast("Picking albums…");
  const r = await attempt(() => post("/api/player/albums", { artist_id }));
  if (!r) return;
  const said = `Playing ${r.name} from the top${r.more ? `, then ${plural(r.more, "more album")}` : ""}`;
  r.undo ? undoToast(said, r.undo) : toast(said);
}

// ---------- the kitchen timer ----------
export function timer() {
  const mine = store.summary.playlists.filter((p) => p.count > 15);
  const d = form("timer-dialog", `<h2>Kitchen timer</h2><p class="page-sub">Pick how long. The last song ends right when the time's up, and Pulsar rings.</p>
    <div class="chips">${[8, 11, 20, 30, 45].map((m) => `<button type="button" class="chip" data-min="${m}">${m} min</button>`).join("")}</div>
    <label class="field">Minutes<input name="minutes" type="number" inputmode="numeric" min="2" max="240" value="11" required></label>
    <label class="field">Songs from<select name="source"><option value="liked">Liked Songs</option>${mine.map((p) => `<option value="playlist:${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label>
    ${closer}<button type="submit" class="pill">Start</button></div>`, async (f) => {
    const r = await attempt(() => post("/api/player/timer", { minutes: Number(f.minutes.value), source: f.source.value }));
    if (!r) return false;
    const said = `${plural(r.songs, "song")}, done at ${hour(new Date(r.ends * 1000))}`;
    r.undo ? undoToast(said, r.undo) : toast(said);
    return true;
  });
  $$("[data-min]", d).forEach((b) => { b.onclick = () => { $("[name=minutes]", d).value = b.dataset.min; $$("[data-min]", d).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); }; });
}
/** Three soft bells, made on the spot. */
export function ring() {
  try {
    const a = new AudioContext(), at = a.currentTime + 0.05;
    [0, 0.45, 0.9].forEach((w) => [880, 1320, 2217].forEach((hz, i) => {
      const o = a.createOscillator(), g = a.createGain();
      o.frequency.value = hz;
      g.gain.setValueAtTime(0, at + w);
      g.gain.linearRampToValueAtTime(0.22 / (i + 1), at + w + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0005, at + w + 1.4);
      o.connect(g).connect(a.destination);
      o.start(at + w);
      o.stop(at + w + 1.5);
    }));
    setTimeout(() => a.close(), 3200);
  } catch { /* no sound allowed here yet */ }
}
export function finished(msg, mine) {
  if (msg.what !== "timer") return;
  if (mine) ring();
  toast("Time's up!");
  if (document.hidden && window.Notification?.permission === "granted") try { new Notification("Time's up!", { body: "The last song just ended." }); } catch { /* phones only allow it from the service worker */ }
}

// ---------- merge ----------
export function merge(first = null) {
  const all = [{ id: "liked", name: "Liked Songs", count: store.summary.liked }, ...store.summary.playlists.filter((p) => p.count)];
  const d = form("merge-dialog", `<h2>Merge playlists</h2><p class="page-sub">Makes a new one with every song once. The ones you pick stay as they are.</p>
    <input type="search" class="copy-field merge-find" placeholder="Find a playlist" aria-label="Find a playlist">
    <ul class="pick-list">${all.map((p) => `<li><label><input type="checkbox" value="${esc(p.id)}"${p.id === first ? " checked" : ""}><span>${esc(p.name)}</span><small>${esc(plural(p.count ?? 0, "song"))}</small></label></li>`).join("")}</ul>
    <label class="field">Name<input name="name" maxlength="120" placeholder="Everything together"></label>
    ${closer}<button type="submit" class="pill">Merge</button></div>`, async (f) => {
    const ids = $$(".pick-list input:checked", f).map((x) => x.value);
    if (ids.length < 2) { toast("Pick at least two"); return false; }
    const name = f.elements.name.value.trim() || ids.map((i) => all.find((p) => p.id === i).name).join(" + ").slice(0, 120);
    const r = await attempt(() => post("/api/playlists/merge", { ids, name }));
    if (!r) return false;
    await store.refreshLibrary();
    location.hash = `#/playlist/${r.id}`;
    toast(`${plural(r.count, "song")}${r.doubles ? `, ${plural(r.doubles, "double")} left out` : ""}`);
    return true;
  });
  $(".merge-find", d).oninput = (e) => { const q = e.target.value.toLowerCase(); $$(".pick-list li", d).forEach((li) => { li.hidden = !$("span", li).textContent.toLowerCase().includes(q) && !$("input", li).checked; }); };
}

// ---------- split ----------
const BY = { artist: "Artist", decade: "Decade", mood: "Mood", tempo: "Tempo" };
export function split(id, name) {
  let by = "artist", timer;
  const d = form("split-dialog", `<h2>Split ${esc(name)}</h2><p class="page-sub">Makes a folder with a playlist for each part. ${esc(name)} stays as it is.</p>
    <div class="chips">${Object.entries(BY).map(([k, w]) => `<button type="button" class="chip" data-by="${k}" aria-pressed="${k === by}">${w}</button>`).join("")}</div>
    <div class="split-parts"></div>${closer}<button type="submit" class="pill">Make them</button></div>`, async () => {
    const make = $$(".pick-list input:checked", d).map((x) => x.value);
    if (!make.length) { toast("Pick at least one"); return false; }
    const r = await attempt(() => post(`/api/playlists/${id}/split`, { by, make }));
    if (!r) return false;
    await store.refreshLibrary();
    location.hash = `#/folder/${r.folder}`;
    toast(`Made ${plural(r.made, "playlist")}`);
    return true;
  });
  const draw = async () => {
    clearTimeout(timer);
    const box = $(".split-parts", d), asked = by, off = new Set($$(".pick-list input:not(:checked)", d).map((x) => x.value));
    if (!$(".pick-list", box)) box.innerHTML = `<p class="empty"><span class="spinner" aria-hidden="true"></span></p>`;
    const r = await attempt(() => post(`/api/playlists/${id}/split`, { by }));
    if (!r || asked !== by || !d.open) return;
    const unknown = r.groups.length === 1 && r.groups[0].name === "Everything else";
    box.innerHTML = `${r.looking?.left || (r.looking && unknown) ? `<p class="setting-sub">Pulsar is still finding out when your albums came out. This list fills in by itself; you can also come back later.</p>` : ""}
      ${unknown && by !== "decade" ? `<p class="setting-sub">${by === "artist" ? "No artist has four songs or more here." : "Pulsar hasn't listened to these songs yet. It does that while they play or download."}</p>` : ""}
      <ul class="pick-list">${r.groups.map((g) => `<li><label><input type="checkbox" value="${esc(g.name)}"${off.has(g.name) || (g.name === "Everything else" && !off.size) ? "" : " checked"}>${coverHTML(g.covers)}<span>${esc(g.name)}</span><small>${esc(plural(g.count, "song"))}</small></label></li>`).join("")}</ul>`;
    if (r.looking) timer = setTimeout(() => d.open && by === asked && draw(), 10000);
  };
  $$("[data-by]", d).forEach((b) => { b.onclick = () => { by = b.dataset.by; $$("[data-by]", d).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); $(".split-parts", d).innerHTML = ""; draw(); }; });
  draw();
}

// ---------- paste a list ----------
export function paste() {
  form("paste-dialog", `<h2>Paste a list of songs</h2><p class="page-sub">One song on each line. "Artist - Title", "Title by Artist", numbered lists and bullets all work, so a list from a friend or from Claude does too.</p>
    <label class="field wide">Songs<textarea name="text" rows="9" spellcheck="false" placeholder="Daft Punk - One More Time&#10;Dreams by Fleetwood Mac" required></textarea></label>
    <label class="field wide">Name<input name="name" maxlength="120" placeholder="Pasted list"></label>
    ${closer}<button type="submit" class="pill">Make a playlist</button></div>`, async (f) => {
    const r = await attempt(() => post("/api/list/paste", { text: f.text.value, name: f.elements.name.value.trim() || "Pasted list" }));
    if (!r) return false;
    toast(`Looking up ${plural(r.job.total, "song")}`, { action: "See how it goes", run: () => (location.hash = "#/import") });
    watch(r.job.id);
    return true;
  });
}
export async function watch(id) {
  for (let i = 0; i < 400; i++) {
    await new Promise((r) => setTimeout(r, 1500));
    const j = (await api("/api/import/jobs").catch(() => null))?.jobs.find((x) => x.id === id);
    if (!j || j.status === "failed") return;
    if (j.status !== "done") continue;
    await store.refreshLibrary();
    return toast(`${j.label}: found ${j.matched} of ${j.total}`, j.playlist_ids[0] ? { action: "Open it", run: () => (location.hash = `#/playlist/${j.playlist_ids[0]}`) } : {});
  }
}

// ---------- time capsules ----------
export function seal(id, name) {
  const next = new Date();
  next.setFullYear(next.getFullYear() + 1);
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  form("seal-dialog", `<h2>Make ${esc(name)} a time capsule</h2><p class="page-sub">It leaves your library and nobody can open it until this day, not even you. Then it comes back.</p>
    <label class="field">Opens on<input name="day" type="date" min="${iso(new Date(Date.now() + 86400000))}" value="${iso(next)}" required></label>
    ${closer}<button type="submit" class="pill">Seal it</button></div>`, async (f) => {
    const opens = new Date(`${f.day.value}T08:00`).getTime() / 1000;
    const r = await attempt(() => post(`/api/capsules/${id}`, { opens }));
    if (!r) return false;
    await store.refreshLibrary();
    location.hash = "#/capsules";
    undoToast(`${name} is sealed until ${day(opens)}`, r.undo, () => { store.refreshLibrary(); ctx.go(); });
    return true;
  });
}
export async function capsules(main, _, alive) {
  const { capsules: all, opened } = await api("/api/capsules");
  if (!alive()) return;
  if (opened.length) store.refreshLibrary();
  const days = (c) => Math.max(1, Math.ceil((c.opens - Date.now() / 1000) / 86400));
  main.innerHTML = `<div class="page look"><a class="look-back" href="#/tidy">Tidy up</a><h1 class="page-title">Time capsules</h1>
    <p class="lede">Playlists that are locked until their day comes. To make one, open a playlist's menu and pick Seal it until a date.</p>
    ${opened.map((c) => `<p class="capsule-open"><a href="#/playlist/${esc(c.id)}"><b>${esc(c.name)}</b> just opened. You sealed it on ${esc(day(c.sealed))}.</a></p>`).join("")}
    ${all.length ? `<ul class="capsules">${all.map((c) => `<li><svg aria-hidden="true"><use href="#i-clock"/></svg><b>${esc(c.name)}</b><span>${esc(plural(c.count, "song"))}, sealed ${esc(day(c.sealed))}</span><strong>${days(c).toLocaleString()}</strong><small>${days(c) === 1 ? "day" : "days"} to go, opens ${esc(day(c.opens))}</small></li>`).join("")}</ul>`
    : opened.length ? "" : `<p class="empty">No capsules yet. A summer playlist you can't open until next year is a good first one.</p>`}</div>`;
}

export function spreadsheet() {
  const a = Object.assign(document.createElement("a"), { href: `/api/library/spreadsheet${getToken() ? `?token=${encodeURIComponent(getToken())}` : ""}`, download: "" });
  document.body.append(a);
  a.click();
  a.remove();
  toast("Your library is saved as a spreadsheet. It opens in Excel, Google Sheets and Numbers.");
}

// ---------- the rows on Tidy up ----------
const ROWS = [
  ["#/picks/unsorted", "i-heart", "Songs in no playlist", "Everything you liked and then lost track of"],
  ["#/picks/skipped", "i-next", "What you always skip", "Songs you keep but never let play"],
  ["#/picks/second", "i-repeat", "Second chances", "Songs you skipped right away, a few months ago"],
  ["#/picks/resting", "i-moon", "Resting songs", "The ones you overplayed, and when they're back"],
  [merge, "i-plus", "Merge playlists", "Pick several, get one, without doubles"],
  [paste, "i-list", "Paste a list of songs", "Any text with one song on each line becomes a playlist"],
  ["#/capsules", "i-clock", "Time capsules", "Playlists locked until a day you picked"],
  [spreadsheet, "i-down", "Your library as a spreadsheet", "Every song, date, play count and star in one file"],
];
export const rowsHTML = () => ROWS.map(([to, icon, title, says], i) => {
  const inside = `<svg aria-hidden="true"><use href="#${icon}"/></svg><span><b>${title}</b><small>${says}</small></span><svg aria-hidden="true"><use href="#i-chev-right"/></svg>`;
  return `<li>${typeof to === "string" ? `<a href="${to}">${inside}</a>` : `<button data-sift="${i}">${inside}</button>`}</li>`;
}).join("");
export const wireRows = (main) => $$("[data-sift]", main).forEach((b) => b.addEventListener("click", () => ROWS[b.dataset.sift][0]()));

// ---------- today, on Home ----------
export async function today(box, alive) {
  const d = await api("/api/today").catch(() => null);
  if (!d || !alive() || !box.isConnected) return;
  d.opened.forEach((c) => toast(`Your time capsule ${c.name} just opened`, { action: "Open it", run: () => (location.hash = `#/playlist/${c.id}`) }));
  if (d.opened.length) store.refreshLibrary();
  const cards = [
    ...(d.album ? [{ id: d.album.id, cover: d.album.cover, over: "Album of the day", title: d.album.name, by: d.album.artists.join(", "), says: d.album.why }] : []),
    ...d.birthdays.map((b) => ({ id: b.id, cover: b.cover, over: "Happy birthday", title: b.name, by: b.artist, says: `Came out ${plural(b.years, "year")} ago today.` })),
    ...(d.then ? [{ tracks: d.then.tracks, href: "#/look", cover: d.then.tracks[0].cover, over: `On this day in ${d.then.year}`, title: d.then.tracks[0].title, by: artists(d.then.tracks[0]),
      says: `You played it ${d.then.times > 1 ? `${d.then.times} times` : "that day"}${d.then.plays > d.then.times ? `, with ${plural(d.then.plays - d.then.times, "other play")}` : ""}.` }] : []),
  ];
  if (!cards.length) return;
  box.innerHTML = `<div class="today">${cards.map((c, i) => `<article class="today-card"><a href="${c.href ?? (c.id ? `#/album/${esc(c.id)}` : `#/search/${encodeURIComponent(`${c.title} ${c.by}`)}`)}">${coverHTML(c.cover)}<span><small>${c.over}</small><b>${esc(c.title)}</b><span>${esc(c.by)}</span><em>${esc(c.says)}</em></span></a>
    ${c.id || c.tracks ? `<button class="big-play" data-today="${i}" aria-label="Play ${esc(c.title)}"><svg><use href="#i-play"/></svg></button>` : ""}</article>`).join("")}</div>`;
  $$("[data-today]", box).forEach((b) => b.addEventListener("click", async () => {
    const c = cards[b.dataset.today];
    if (c.tracks) return ctx.play(store.absorb(c.tracks), 0, { shuffle: false, source: { href: c.href, title: c.over, kind: "Your listening" } });
    const a = await attempt(() => api(`/api/album/${encodeURIComponent(c.id)}`));
    if (a) ctx.play(store.absorb(a.tracks), 0, { shuffle: false, source: { href: `#/album/${a.id}`, title: a.name, kind: "Album" } });
  }));
}
