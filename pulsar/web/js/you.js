// The pages behind your picture: Listening stats (week by week), Recents, and on a phone the
// Settings list. Laid out like Spotify's phone app; computers get the same pages, wider.

import { api, post } from "./api.js";
import { $, $$, esc, artists, plural, toast, attempt, copyText, coverHTML, openMenu, zoom } from "./ui.js";
import * as store from "./store.js";
import { use } from "./later.js";

let kit;  // { ctx, TrackList, topPage }: what these pages need from views.js
export const init = (k) => { kit = k; };

/** The bar at the top of a page on a phone: back, the page's name, and one button. */
export const subHead = (title, action = "", back = "#/home") => `<div class="sub-head only-phone">
  <a class="round-btn" data-back href="${back}" aria-label="Back"><svg><use href="#i-chev-left"/></svg></a><b>${esc(title)}</b><span>${action}</span></div>`;

/** Pages that don't bring that bar get one here, so there's a way back from everywhere (a phone's home-screen app has no
 *  Back button of its own). Albums, artists and playlists keep their big title and only get the button. Games and the like
 *  draw themselves again at every step, so it's looked at again each time. tabs: pages that are a tap away anyway. */
export function phoneHeads(main, tabs) {
  const add = () => {
    const page = $(":scope > .page", main), hero = $(":scope > .hero", main), at = hero ? main : page;
    if (!at || tabs(main.dataset.page) || $("[data-back].round-btn", main)) return;
    const title = hero ? null : $(":scope > .page-title, :scope > :is(.week-head, .map-head) .page-title", page);
    at.insertAdjacentHTML("afterbegin", subHead("", "", $(":scope > .look-back, :scope > .map-head > .look-back", page ?? main)?.getAttribute("href") || "#/home"));
    const head = at.firstElementChild;
    if (!title) return head.classList.add("over");
    const say = () => { $("b", head).textContent = title.textContent; };
    say();
    new MutationObserver(say).observe(title, { childList: true, characterData: true, subtree: true });  // "Yes! 120 points"
  };
  new MutationObserver(() => { add(); showChosen(main); }).observe(main, { childList: true });
}
/** On a phone a row of tabs goes off the side: the one you're on is scrolled into it. */
export function showChosen(main) {
  if (innerWidth > 720) return;
  for (const row of $$(".chips, .home-chips, .seg", main)) {
    const on = $('[aria-current="page"], [aria-pressed="true"], [aria-selected="true"]', row);
    if (!on || row.scrollWidth <= row.clientWidth) continue;
    const a = row.getBoundingClientRect(), b = on.getBoundingClientRect();
    row.scrollLeft += b.left - a.left - (a.width - b.width) / 2;
  }
}

let steps = 0;  // pages opened since Pulsar started: with none, Back has nowhere to go but the link
window.addEventListener("hashchange", () => { steps += 1; });
document.addEventListener("click", (e) => {
  const b = e.target.closest("a[data-back]");  // the way back is always a link; other buttons put things back
  if (b && steps) { e.preventDefault(); steps -= 2; history.back(); }
});

// ---------- listening stats ----------
const day = (at, opts) => new Date(at * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric", ...opts });
/** "Dec 21 to 27", or "Dec 28 to Jan 3" */
export function weekName(start, end) {
  const a = new Date(start * 1000), b = new Date((end - 43200) * 1000);  // the Sunday, whatever the clocks did
  return `${day(start)} to ${a.getMonth() === b.getMonth() ? b.getDate() : day(end - 43200)}`;
}
const whenWords = (back) => (back === 0 ? "this week" : back === 1 ? "last week" : "that week");
const RANGES = [["", "By week"], ["month", "Last 4 weeks"], ["half", "Last 6 months"], ["all", "All time"]];
export const rangeChips = (on) => `<div class="chips stats-chips" role="group" aria-label="Time range">${RANGES.map(([k, label]) =>
  `<a class="chip" href="#/stats${k && `/${k}`}" ${k === on ? 'aria-current="page"' : ""}>${label}</a>`).join("")}</div>`;

const fan = (covers, round) => `<div class="stat-fan${round ? " round" : ""}">${covers.slice(0, 3).map((c) => coverHTML(c, { round })).join("")}</div>`;

export async function week(main, arg, alive) {
  const [, n = "0", part = ""] = arg.split("/");
  const back = Math.max(0, Math.min(520, Number(n) || 0));
  const d = await api(`/api/stats/week?back=${back}`);
  if (!alive()) return;
  store.absorb(d.top_tracks); store.absorb(d.new_tracks);
  const name = weekName(d.start, d.end), when = whenWords(back);
  const at = (p) => `#/stats/week/${back}/${p}`;
  if (part) return weekPart(main, part, d, name, when);

  const before = d.weeks.at(-2)?.minutes ?? 0, diff = d.minutes - before;
  const versus = !before ? "" : !back ? `<b>${before.toLocaleString()}</b> last week` : !diff ? "Same as the week before" : `<b>${Math.abs(diff).toLocaleString()} ${diff > 0 ? "more" : "fewer"}</b> than the week before`;
  const song = d.top_tracks[0], artist = d.top_artists[0], fresh = d.new_tracks;
  const card = (href, label, body) => `<a class="stat-card" href="${href}"><span class="stat-name">${label}<svg aria-hidden="true"><use href="#i-chev-right"/></svg></span>${body}</a>`;
  main.innerHTML = `<div class="page week-page">
    ${subHead("Listening stats", d.plays ? `<button class="round-btn" data-share aria-label="Share"><svg><use href="#i-share"/></svg></button>` : "")}
    <h1 class="page-title">Listening stats</h1>
    ${rangeChips("")}
    <a class="stat-card look-link" href="#/look"><span class="stat-name">Look back<svg aria-hidden="true"><use href="#i-chev-right"/></svg></span><small>On this day, your calendar, streaks, milestones and the time machine</small></a>
    <div class="week-head"><div><h2>${back === 0 ? "This week" : back === 1 ? "Last week" : name}</h2>${back < 2 ? `<p>${name}</p>` : ""}</div>
      ${d.plays ? `<button class="ghost small only-desktop" data-share>Share</button>` : ""}
      <a class="round-btn" href="#/stats/week/${back + 1}" aria-label="The week before"><svg><use href="#i-chev-left"/></svg></a>
      ${back ? `<a class="round-btn" href="#/stats/week/${back - 1}" aria-label="The week after"><svg><use href="#i-chev-right"/></svg></a>` : `<span class="round-btn" aria-disabled="true"><svg><use href="#i-chev-right"/></svg></span>`}</div>
    ${d.plays ? `<div class="stat-grid"><div>
        ${card(at("minutes"), "Minutes listened", `<strong class="stat-big" data-count="${d.minutes}">${d.minutes.toLocaleString()}</strong><small>${versus || plural(d.plays, "play")}</small>`)}
        ${song ? card(at("songs"), "Top song", `<strong>${esc(song.title)}</strong>${coverHTML(song.cover)}`) : ""}
      </div><div>
        ${fresh.length ? card(at("new"), "New to you", `${fan(fresh.map((t) => t.cover))}<strong>${plural(fresh.length, "song")}</strong><small>First time you played ${fresh.length === 1 ? "it" : "them"}</small>`) : ""}
        ${artist ? card(at("artists"), "Top artist", `<strong>${esc(artist.name)}</strong>${coverHTML(artist.cover, { round: true })}`) : ""}
      </div></div>`
    : `<p class="empty">Nothing played ${when}${back ? "" : " yet"}. Songs you play on any of your devices count here.</p>`}
  </div>`;
  const picture = () => use("past", (m) => m.picture({ title: `My week, ${name}`, big: d.minutes.toLocaleString(), unit: "minutes of music", songs: d.top_tracks, names: d.top_artists.map((a) => a.name) }));
  $$("[data-share]", main).forEach((b) => b.addEventListener("click", () => openMenu(b, [{ text: "As a picture", icon: "i-image", run: picture }, { text: "As text", icon: "i-link", run: () => share([
    `My week in music, ${name}`, `${plural(d.minutes, "minute")} listened`,
    song && `Top song: ${song.title} by ${artists(song)}`, artist && `Top artist: ${artist.name}`].filter(Boolean).join("\n")) }])));
}

/** The phone's own share sheet, or the clipboard where there isn't one. */
export async function share(text) {
  if (navigator.share && matchMedia("(pointer: coarse)").matches) {
    try { return await navigator.share({ text }); } catch (e) { if (e.name === "AbortError") return; }
  }
  copyText(text, "Copied, ready to paste");
}

function weekPart(main, part, d, name, when) {
  const page = (title, line, body) => {
    main.innerHTML = `<div class="page week-page">${subHead(title, "", `#/stats/week/${d.back}`)}
      <p class="week-when">${name}</p><h1 class="week-line">${line}</h1>${body}</div>`;
  };
  if (part === "minutes") {
    const most = Math.max(1, ...d.weeks.map((w) => w.minutes));
    return page("Minutes listened", `You listened for <em>${plural(d.minutes, "minute")}</em> ${when}.`, `<div class="week-bars">${d.weeks.map((w, i) => {
      const back = d.back + d.weeks.length - 1 - i;
      return `<a href="#/stats/week/${back}/minutes"${back === d.back ? ' aria-current="page"' : ""}><span>${back === 0 ? "This week" : weekName(w.start, w.start + 7 * 86400)}</span>
        <i style="--part:${w.minutes / most}"></i><b>${w.minutes.toLocaleString()} min</b></a>`;
    }).reverse().join("")}</div>`);
  }
  if (part === "artists") {
    page("Top artists", `You listened to <em>${plural(d.artists, "artist")}</em> ${when}.`, `<ol class="big-rows">${d.top_artists.map((a, i) => `<li>
      <span class="big-n">${i + 1}</span>${a.artist_id ? `<a href="#/artist/${esc(a.artist_id)}">` : "<div>"}${coverHTML(a.cover, { round: true })}<span><b>${esc(a.name)}</b><small>${plural(a.plays, "play")}</small></span>${a.artist_id ? "</a>" : "</div>"}</li>`).join("")}</ol>`);
    return;
  }
  const fresh = part === "new", list = fresh ? d.new_tracks : d.top_tracks;
  page(fresh ? "New to you" : "Top songs",
    fresh ? `You heard <em>${plural(list.length, "song")}</em> for the first time ${when}.` : `You listened to <em>${plural(d.songs, "song")}</em> ${when}.`,
    `<ol class="big-rows">${list.map((t, i) => `<li data-i="${i}"><span class="big-n">${i + 1}</span>
      <button data-play aria-label="Play ${esc(t.title)}">${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small>${t.plays ? `<small>${plural(t.plays, "play")}</small>` : ""}</span></button>
      <button class="icon-btn" data-more aria-label="More for ${esc(t.title)}" aria-haspopup="menu"><svg><use href="#i-more"/></svg></button></li>`).join("")}</ol>`);
  const rows = $(".big-rows", main);
  rows.addEventListener("click", (e) => {
    const i = Number(e.target.closest("li")?.dataset.i);
    const more = e.target.closest("[data-more]");
    if (more) return kit.ctx.trackMenu(more, list[i]);
    if (e.target.closest("[data-play]")) kit.ctx.play(list, i, { source: { href: location.hash, title: `${fresh ? "New to you" : "Top songs"}, ${name}`, kind: "Your listening" } });
  });
}

// ---------- Recents ----------
const dayName = (at) => {
  const d = new Date(at * 1000), days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5);
  return days === 0 ? "Today" : days === 1 ? "Yesterday" : day(at, { year: "numeric" });
};
const GROUP_COVERS = { "#/liked": "liked", "#/downloads": "saved", "#/local": "local" };

/** Plays, newest first, as days; in each day one entry per playlist or album they came from. */
export function groupPlays(tracks, nameOf = dayName) {
  const days = [];
  for (const t of tracks) {
    const name = nameOf(t.played_at);
    if (days.at(-1)?.name !== name) days.push({ name, at: t.played_at, groups: new Map() });
    const groups = days.at(-1).groups, key = t.played_from?.href ?? "";
    if (!groups.has(key)) groups.set(key, { from: t.played_from ?? null, tracks: [] });
    groups.get(key).tracks.push(t);
  }
  return days.map((d) => ({ ...d, groups: [...d.groups.values()] }));
}

function groupHTML(g, key, open) {
  const n = `${plural(g.tracks.length, "song")} played`, from = g.from;
  const mine = from && store.summary.playlists.find((p) => from.href === `#/playlist/${p.id}`);
  const covers = [...new Set(g.tracks.map((t) => t.cover).filter(Boolean))];
  const kind = from && GROUP_COVERS[from.href];
  const cover = from ? coverHTML(mine?.covers?.length ? mine.covers : covers, { kind }) : `<span class="stack${covers.length > 1 ? " many" : ""}">${coverHTML(covers[0])}</span>`;
  const text = from ? `<b>${esc(mine?.name ?? from.title)}</b><small>${[n, from.kind, mine?.owner].filter(Boolean).map(esc).join(" • ")}</small>`
    : `<b>${n}</b><small>${esc([...new Set(g.tracks.map((t) => t.title))].join(", "))}</small>`;
  return `<div class="recent" data-key="${esc(key)}"><div class="recent-row">
      ${from ? `<a class="recent-main" href="${esc(from.href)}">` : `<button class="recent-main" data-open>`}${cover}<span>${text}</span>${from ? "</a>" : "</button>"}
      <button class="recent-open" data-open aria-expanded="${open}" aria-label="Show the songs"><svg><use href="#i-chev-right"/></svg></button></div>
    <div class="recent-songs"${open ? "" : " hidden"}></div></div>`;
}

export async function recents(main, _, alive) {
  let [page, { weeks }] = await Promise.all([api("/api/history"), api("/api/stats/week")]);
  if (!alive()) return;
  main.innerHTML = `<div class="page recents-page">${subHead("Recents")}<h1 class="page-title">Recents</h1><div id="days"></div>
    <button class="ghost" id="older" hidden>Show older</button></div>`;
  const box = $("#days"), all = [], opened = new Set();
  let groups = {};
  const draw = () => {
    store.absorb(page.tracks);
    all.push(...page.tracks);
    // Every Monday the week before is wrapped up, and shows here like Spotify does it.
    const done = weeks.slice(0, -1).map((w, i) => ({ ...w, back: weeks.length - 1 - i, end: weeks[i + 1].start }))
      .filter((w) => w.minutes && (!page.next || w.end >= all.at(-1).played_at));
    const days = groupPlays(all);
    for (const w of done) {
      const name = dayName(w.end), there = days.find((d) => d.name === name);
      there ? (there.week = w) : days.push({ name, at: w.end, groups: [], week: w });
    }
    days.sort((a, b) => b.at - a.at);
    groups = {};
    box.innerHTML = days.map((d) => `<section class="day"><h2>${esc(d.name)}</h2>
      ${d.week ? `<div class="recent"><a class="recent-row" href="#/stats/week/${d.week.back}"><span class="recent-main"><span class="cover stats-cover"><svg><use href="#i-chart"/></svg></span><span><b>Listening stats</b><small>${weekName(d.week.start, d.week.end)}</small></span></span>
        <span class="recent-go"><svg aria-hidden="true"><use href="#i-chev-right"/></svg></span></a></div>` : ""}
      ${d.groups.map((g) => { const key = `${d.name}|${g.from?.href ?? ""}`; groups[key] = g; return groupHTML(g, key, opened.has(key)); }).join("")}</section>`).join("")
      || `<p class="empty">Songs you play show up here.</p>`;
    $$(".recent[data-key]", box).forEach((el) => opened.has(el.dataset.key) && fill(el));
    $("#older").hidden = !page.next;
  };
  const fill = (el) => {
    const list = $(".recent-songs", el);
    if (!list.childElementCount) new kit.TrackList(list, groups[el.dataset.key].tracks);
  };
  box.addEventListener("click", (e) => {
    const b = e.target.closest("[data-open]");
    if (!b) return;
    const el = b.closest(".recent"), show = !opened.delete(el.dataset.key);
    if (show) { opened.add(el.dataset.key); fill(el); }
    $(".recent-songs", el).hidden = !show;
    $(".recent-open", el).setAttribute("aria-expanded", show);
  });
  $("#older").addEventListener("click", async (e) => {
    e.target.disabled = true;
    const r = await attempt(() => api(`/api/history?before=${page.next}`));
    e.target.disabled = false;
    if (r && alive()) { page = r; draw(); }
  });
  draw();
}

// ---------- Settings on a phone: a list first, then one part at a time ----------
// Every block is still on the one Settings page. This only says which part each belongs to.
export const PARTS = [
  ["people", "i-people", "Profiles and friends", "Profiles • Parental controls • Friends • Concerts", ["#people-block"]],
  ["display", "i-note", "Content and display", "Design • Colors • Folders", ["#appearance-block"]],
  ["playback", "i-volume", "Playback", "Autoplay • Crossfade • Alarm • Shortcuts", ["#playback-block", "#touch-block", "#alarm-block", "#tuner-block", "#radio-block", "#calls-block", "#watch-block", "#hotkeys-block", "#hey-block", "#air-block", "#games-block"]],
  ["quality", "i-chart", "Media quality", "Equalizer • Sound quality • Lyrics", ["#eq-block", "#sound-block", "#quality-block", "#saver-block", "#whisper-block"]],
  ["devices", "i-speaker", "Apps and devices", "Spotify • YouTube • TV • Lights • Your other devices", ["#spotify-block", "#youtube-block", "#share-block", "#secure-block", "#phone-block", "#claude-block", "#panel-block", "#plugins-block", "#tv-block", "#lights-block", "#keys-block", "#send-block", "#sharein-block", "#ha-block", "#brain-block", "#siri-block", "#scrobble-block", "#discord-block", "#sync-block"]],
  ["offline", "i-down", "Downloads and files", "Downloads • Music folders", ["#downloads-block", "#folders-block"]],
  ["about", "i-info", "Updates and help", "Version • Backups • Moving • Debugging", ["#updates-block", "#backup-block", "#move-block", "#space-block", "#trouble-block", "#debug-block", "#helpers-block"]],
];

export function settingsList(main, arg) {
  const page = $(".page", main), part = PARTS.find((p) => p[0] === arg);
  for (const [id, , , , blocks] of PARTS) for (const b of blocks) { const el = $(b, page); if (el) el.dataset.part = id; }
  page.classList.add("settings-page");
  page.dataset.part = part?.[0] ?? "";
  if (part) $$(`[data-part="${part[0]}"]`, page).forEach((b) => b.classList.add("in-part"));
  page.insertAdjacentHTML("afterbegin", part ? subHead(part[2], "", "#/settings")
    : `${subHead("Settings", `<button class="round-btn" data-find aria-label="Search settings"><svg><use href="#i-search"/></svg></button>`)}
      <input class="settings-find only-phone" type="search" placeholder="Search settings" aria-label="Search settings" hidden>
      <div class="settings-tiles only-phone"><button data-tile="sleep" aria-haspopup="menu"><svg aria-hidden="true"><use href="#i-moon"/></svg><b>Sleep timer</b><span></span></button>
        <button data-tile="private"><svg aria-hidden="true"><use href="#i-hide"/></svg><b>Private session</b><span></span></button></div>`);
  if (part) {  // on a PC it's all one page: go to where that part starts
    if (innerWidth > 720 && !main.scrollTop) requestAnimationFrame(() => { const at = $(".in-part", page); if (at?.isConnected) main.scrollTop += (at.getBoundingClientRect().top - main.getBoundingClientRect().top) / zoom() - 16; });
    return;
  }
  page.insertAdjacentHTML("beforeend", `<nav class="settings-list only-phone" aria-label="Settings">${PARTS.map(([id, icon, name, what]) =>
    `<a href="#/settings/${id}"><svg aria-hidden="true"><use href="#${icon}"/></svg><span><b>${name}</b><small>${what}</small></span><svg class="go" aria-hidden="true"><use href="#i-chev-right"/></svg></a>`).join("")}
    <a href="#/settings/history"><svg aria-hidden="true"><use href="#i-clock"/></svg><span><b>Version history</b><small>What each update changed</small></span><svg class="go" aria-hidden="true"><use href="#i-chev-right"/></svg></a></nav>`);
  const find = $(".settings-find", page), rows = $$(".settings-list a", page);
  $("[data-find]", page).addEventListener("click", () => { find.hidden = !find.hidden; find.hidden ? ((find.value = ""), filter()) : find.focus(); });
  const words = rows.map((r, i) => `${r.textContent} ${PARTS[i] ? PARTS[i][4].map((b) => $(b, page)?.textContent ?? "").join(" ") : ""}`.toLowerCase());
  const filter = () => rows.forEach((r, i) => { r.hidden = !words[i].includes(find.value.trim().toLowerCase()); });
  find.addEventListener("input", filter);
  $('[data-tile="sleep"]', page).addEventListener("click", (e) => kit.ctx.sleepMenu(e.currentTarget));
  $('[data-tile="private"]', page).addEventListener("click", () => setPrivate(!kit.ctx.isPrivate()));
  drawTiles();
}

export async function setPrivate(on) {
  const r = await attempt(() => post("/api/player/private", { on }));
  if (r) toast(r.private ? "Private session is on. What you play isn't added to Recents or your stats." : "Private session is off");
}

/** The two tiles follow the player: main.js calls this on every change. */
export function drawTiles() {
  const box = $(".settings-tiles");
  const ctx = kit?.ctx;
  $$("[data-private]").forEach((b) => { b.checked = !!ctx?.isPrivate(); });
  if (!box || !ctx) return;
  const sleep = $('[data-tile="sleep"]', box), priv = $('[data-tile="private"]', box);
  $("span", sleep).textContent = ctx.sleepWords() || "Off";
  sleep.classList.toggle("on", !!ctx.sleepWords());
  $("span", priv).textContent = ctx.isPrivate() ? "On" : "Off";
  priv.classList.toggle("on", ctx.isPrivate());
}
