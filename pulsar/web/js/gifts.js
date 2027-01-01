// What friends give each other (pulsar/gifts.py): mixtapes (#/tapes, #/tape, #/mixtape), an album for an album (#/swap),
// playlist battles in a group (#/battle), voice notes, and a playlist as a web page anyone can open.

import { api, post } from "./api.js";
import * as store from "./store.js";
import { subHead } from "./you.js";
import { groupPic, newGroup } from "./circles.js";
import { $, $$, art, artists, attempt, confirmBox, copyText, coverHTML, esc, openDialog, openMenu, plural, toast } from "./ui.js";

let ctx, people;
export const init = (c, p) => { ctx = c; people = p; };
const icon = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;
const pals = () => people.friends().friends.filter((f) => f.state === "friend");
const date = (s) => new Date(s * 1000).toLocaleDateString(undefined, { month: "long", day: "numeric" });
let redraw = null;  // the page on screen, when friends' news should change it
const watch = (cleanup, fn) => { redraw = fn; cleanup(() => { redraw = null; }); };
export function onEvent(msg) {
  if (msg.gift) toast(msg.gift, { action: msg.ok, run: () => (location.hash = msg.href) });
  redraw?.();
}

// ---------- find a song to put in ----------
/** A search box over your likes and all of YouTube Music. Resolves with the songs you picked. */
export function pickSongs(title, { one = false, has = [] } = {}) {
  const d = openDialog("find-song", "sift-dialog"), got = [];
  let shown = [], likes = [], wait, asked = 0;
  d.innerHTML = `<h2>${esc(title)}</h2><input type="search" class="copy-field" placeholder="A song or an artist" aria-label="Find a song"><ul class="pick-list find-list"></ul><div class="dialog-actions"><button class="ghost" data-close>${one ? "Cancel" : "Done"}</button></div>`;
  const list = $("ul", d), input = $("input", d);
  const draw = (rows) => { shown = rows; list.innerHTML = rows.map((t, i) => `<li><button data-i="${i}"${[...has, ...got].some((x) => x.id === t.id) ? " disabled" : ""}>${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc(artists(t))}</small></span>${icon("i-plus")}</button></li>`).join("") || `<li class="empty">Nothing found</li>`; };
  const mine = () => { const q = input.value.toLowerCase(); draw(likes.filter((t) => `${t.title} ${artists(t)}`.toLowerCase().includes(q)).slice(0, 40)); };
  api("/api/likes").then((r) => { const now = ctx.current(); likes = [...(now ? [now] : []), ...r.tracks.filter((t) => t.id !== now?.id)]; if (!input.value) mine(); }).catch(() => {});
  input.oninput = () => {
    clearTimeout(wait); mine();
    const q = input.value.trim(), me = ++asked;
    if (q.length > 1) wait = setTimeout(async () => { const r = await api(`/api/search?q=${encodeURIComponent(q)}&kind=songs`).catch(() => null); if (r && me === asked) draw([...shown.slice(0, 5), ...r.tracks.filter((t) => !shown.slice(0, 5).some((x) => x.id === t.id))]); }, 350);
  };
  return new Promise((done) => {
    d.onclick = (e) => {
      const b = e.target.closest("button");
      if (b?.dataset.close !== undefined) return d.close();
      if (b?.dataset.i === undefined) return;
      got.push(shown[b.dataset.i]); b.disabled = true;
      if (one) d.close();
    };
    d.addEventListener("close", () => done(got), { once: true });
    d.showModal(); input.focus();
  });
}

// ---------- mixtapes ----------
const LOOKS = ["Cream", "Midnight", "Peach", "Mint", "Violet", "Chrome"], DRAFT = "pulsar.tape";
const tapeHTML = (t, side = "A") => `<div class="mixtape" data-look="${esc(t.look)}"><div class="mt-label"><i>${side}</i><b>${esc(t.name || "Name your tape")}</b><small>${esc(t.who ?? "")}</small><span class="mt-window"><u></u><u></u></span></div><span class="mt-foot"></span></div>`;

export async function tapes(main, alive, cleanup) {
  const load = async () => {
    const d = await api("/api/gifts");
    if (!alive()) return;
    const got = d.tapes.filter((t) => t.from), sent = d.tapes.filter((t) => !t.from);
    const row = (t) => `<a class="tape-card" href="#/tape/${esc(t.id)}">${t.from && !t.opened ? `<span class="gift-wrap" data-look="${esc(t.look)}">${icon("i-heart")}</span><b>A tape from ${esc(t.who)}</b><small>Unwrap it</small>` : `${tapeHTML(t)}<b>${esc(t.name)}</b><small>${t.from ? `From ${esc(t.who)}` : `To ${esc(t.who)}, ${t.opened ? "unwrapped" : "not unwrapped yet"}`} • ${plural(t.songs, "song")}</small>`}</a>`;
    main.innerHTML = `<div class="page">${subHead("Mixtapes")}<h1 class="page-title">Mixtapes</h1><p class="lede">Two sides, a cover, and notes in the margins. Made for one person.</p><a class="pill" href="#/mixtape">Make one</a>
      ${got.length ? `<h2 class="shelf-title">Made for you</h2><div class="tape-grid">${got.map(row).join("")}</div>` : ""}${sent.length ? `<h2 class="shelf-title">Made by you</h2><div class="tape-grid">${sent.map(row).join("")}</div>` : ""}</div>`;
  };
  watch(cleanup, load);
  await load();
}

export async function tape(main, id, alive) {
  let t = await api(`/api/tapes/${id}`), side = 0;
  if (!alive()) return;
  const gift = t.from && !t.opened;
  const draw = () => {
    const n = (i) => t.sides[i].length;
    main.innerHTML = `<div class="page tape-page">${subHead("Mixtape")}<div class="tape-top">${tapeHTML(t, "AB"[side])}<div><h1 class="page-title">${esc(t.name)}</h1><p class="page-sub">${t.from ? `Made for you by ${esc(t.who)}` : `Made for <b>${esc(t.who)}</b>${t.opened ? `, unwrapped ${date(t.opened)}` : ""}`}</p>${t.note ? `<p class="hand">${esc(t.note)}</p>` : ""}
      <p class="lineup-acts"><button class="pill" data-play="0">${icon("i-play")}Play side ${"AB"[side]}</button>${n(1 - side) ? `<button class="ghost" data-flip>Flip it over</button>` : ""}<button class="icon-btn" data-more aria-label="More" aria-haspopup="menu">${icon("i-more")}</button></p></div></div>
      <h2 class="shelf-title">Side ${"AB"[side]}</h2><ol class="tape-songs">${t.sides[side].map((s, i) => `<li><button data-play="${i}"${s.id && !s.blocked ? "" : " disabled"}>${coverHTML(s.cover)}<span><b>${esc(s.title)}</b><small>${esc(artists(s))}</small></span></button>${s.w ? `<p class="hand">${esc(s.w)}</p>` : ""}</li>`).join("")}</ol></div>`;
  };
  const play = (at) => {  // this side from here, then the other one, in the order it was made
    const list = [...t.sides[side], ...(side ? [] : t.sides[1])], start = list[at], can = list.filter((s) => s.id && !s.blocked);
    if (can.length) ctx.play(can, Math.max(0, can.indexOf(start)), { shuffle: false, source: { href: `#/tape/${t.id}`, title: t.name, kind: "Mixtape" } });
  };
  main.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b || !main.querySelector(".tape-page")) return;
    if (b.dataset.open !== undefined) {
      b.disabled = true; b.classList.add("torn");
      const r = await attempt(() => post(`/api/tapes/${id}/open`));
      setTimeout(() => { if (!alive() || !r) return; t = r; draw(); $(".mixtape", main).classList.add("fresh"); play(0); }, matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 900);
    }
    if (b.dataset.play !== undefined) play(Number(b.dataset.play));
    if (b.dataset.flip !== undefined) { side = 1 - side; draw(); $(".mixtape", main).classList.add("flipped"); }
    if (b.dataset.more !== undefined) openMenu(b, [
      { text: "Save as a playlist", icon: "i-plus", run: async () => { const p = await attempt(() => post("/api/playlists", { name: t.name })); if (p && await attempt(() => post(`/api/playlists/${p.id}/tracks`, { tracks: t.sides.flat().filter((s) => s.id).map(store.clean) }))) { await store.refreshLibrary(); toast(`${t.name} is in Your Library`); } } },
      { text: "Delete it here", icon: "i-trash", run: async () => { if (await confirmBox(`Delete ${t.name}?`, `${t.who} keeps their copy.`, "Delete") && await attempt(() => api(`/api/tapes/${id}`, { method: "DELETE" }))) location.hash = "#/tapes"; } }]);
  };
  if (!gift) return draw();
  main.innerHTML = `<div class="page tape-page unwrap">${subHead("Mixtape")}<h1 class="page-title">${esc(t.who)} made you something</h1><button data-open class="gift-wrap" data-look="${esc(t.look)}" aria-label="Unwrap it">${icon("i-heart")}</button><p class="lede">Tap to unwrap it.</p></div>`;
}

export async function makeTape(main, arg, alive) {
  if (!pals().length) await people.reload();  // opened before the friends were in
  if (!alive()) return;
  let t = { friend: "", name: "", note: "", look: 0, sides: [[], []] };
  try { t = { ...t, ...JSON.parse(localStorage.getItem(DRAFT)) }; } catch {}
  const from = pals();
  if (from.some((f) => f.id === arg)) t.friend = arg;
  if (!from.some((f) => f.id === t.friend)) t.friend = from[0]?.id ?? "";
  if (!from.length) { main.innerHTML = `<div class="page">${subHead("Make a mixtape")}<h1 class="page-title">Make a mixtape</h1><p class="empty">A tape is made for somebody. <a href="#/friends"><b>Add a friend</b></a> first.</p></div>`; return; }
  const keep = () => { localStorage.setItem(DRAFT, JSON.stringify(t)); $(".mixtape", main)?.replaceWith(document.createRange().createContextualFragment(tapeHTML({ ...t, who: `for ${from.find((f) => f.id === t.friend)?.name ?? ""}` }))); };
  const time = (s) => { const m = Math.round(s.reduce((a, x) => a + (x.track.duration || 0), 0) / 60); return s.length ? `${plural(s.length, "song")}, ${m} min` : "Empty"; };
  const sides = () => { $(".tape-sides", main).innerHTML = t.sides.map((s, k) => `<section><div class="shelf-head"><h2 class="shelf-title">Side ${"AB"[k]}</h2><small>${time(s)}</small></div><ol class="tape-songs">${s.map((x, i) => `<li data-k="${k}" data-i="${i}"><div class="tape-row">${coverHTML(x.track.cover)}<span><b>${esc(x.track.title)}</b><small>${esc(artists(x.track))}</small></span><button class="icon-btn up" data-up aria-label="Move ${esc(x.track.title)} up"${i ? "" : " disabled"}>${icon("i-chev-down")}</button><button class="icon-btn" data-swap aria-label="Move ${esc(x.track.title)} to the other side">${icon("i-repeat")}</button><button class="icon-btn" data-out aria-label="Take ${esc(x.track.title)} out">${icon("i-x")}</button></div><input class="hand" maxlength="140" placeholder="Write next to it" aria-label="Note for ${esc(x.track.title)}" value="${esc(x.words)}"></li>`).join("")}</ol><button class="ghost" data-add="${k}">Add songs</button></section>`).join(""); };
  main.innerHTML = `<div class="page tape-maker">${subHead("Make a mixtape")}<h1 class="page-title">Make a mixtape</h1><div class="tape-top">${tapeHTML(t)}<form><label class="field">For<select name="friend">${from.map((f) => `<option value="${esc(f.id)}"${f.id === t.friend ? " selected" : ""}>${esc(f.name)}</option>`).join("")}</select></label><label class="field">Name<input name="name" maxlength="60" value="${esc(t.name)}" placeholder="For the drive home"></label><label class="field">A note<textarea name="note" rows="3" maxlength="600" placeholder="Why these songs">${esc(t.note)}</textarea></label>
    <div class="tape-looks" role="group" aria-label="How it looks">${LOOKS.map((l, i) => `<button type="button" data-look="${i}" aria-pressed="${i === t.look}" aria-label="${l}" title="${l}"></button>`).join("")}</div></form></div><div class="tape-sides"></div><p class="lineup-acts"><button class="pill" data-send>${icon("i-send")}Wrap it and send it</button></p><p class="fine">It goes from your PC to theirs, locked like your messages. Your own files show up by name only.</p></div>`;
  sides(); keep();
  $("form", main).oninput = (e) => { if (e.target.name) { t[e.target.name] = e.target.value; keep(); } };
  $("form", main).onsubmit = (e) => e.preventDefault();
  $(".tape-sides", main).oninput = (e) => { const li = e.target.closest("li"); t.sides[li.dataset.k][li.dataset.i].words = e.target.value; localStorage.setItem(DRAFT, JSON.stringify(t)); };
  $(".tape-maker", main).onclick = async (e) => {
    const b = e.target.closest("button"), li = b?.closest("li"), k = Number(li?.dataset.k), i = Number(li?.dataset.i), x = b?.dataset;
    if (!b) return;
    if (x.look !== undefined) { t.look = Number(x.look); $$("[data-look][aria-pressed]", main).forEach((o) => o.setAttribute("aria-pressed", String(o === b))); return keep(); }
    if (x.add) {
      const got = await pickSongs(`Songs for side ${"AB"[x.add]}`, { has: t.sides.flat().map((s) => s.track) });
      if (!alive()) return;
      const room = 30 - t.sides.flat().length;
      if (got.length > room) toast("A tape holds 30 songs");
      t.sides[x.add].push(...got.slice(0, room).map((s) => ({ track: { ...store.clean(s), cover: s.cover, duration: s.duration }, words: "" })));
    } else if (x.up !== undefined) t.sides[k].splice(i - 1, 0, t.sides[k].splice(i, 1)[0]);
    else if (x.swap !== undefined) t.sides[1 - k].push(t.sides[k].splice(i, 1)[0]);
    else if (x.out !== undefined) t.sides[k].splice(i, 1);
    else if (x.send !== undefined) {
      if (!t.name.trim()) { $("[name=name]", main).focus(); return toast("Give it a name first"); }
      b.disabled = true;
      const r = await attempt(() => post("/api/tapes", t));
      b.disabled = false;
      if (!r) return;
      localStorage.removeItem(DRAFT);
      toast(`${t.name} is on its way to ${r.who}. You'll hear when they unwrap it.`);
      return void (location.hash = `#/tape/${r.id}`);
    }
    keep(); sides();
  };
}

// ---------- an album for an album ----------
const starsHTML = (n) => `<span class="star-row" role="img" aria-label="${n} of 5 stars">${[1, 2, 3, 4, 5].map((i) => `<i class="${i <= n ? "on" : ""}">${icon("i-star")}</i>`).join("")}</span>`;
/** A page for somebody, opened without saying who: why it's empty, or null when there are friends to pick from. */
async function nobody() {
  await people.reload();
  const d = people.friends();
  return d.off_here ? `<p class="empty">Friends and messages are off on this profile.</p>` : pals().length ? null
    : `<p class="empty">${d.on ? "It takes a friend with Pulsar." : "It takes a friend with Pulsar, so turn on friends first."}</p><a class="pill" href="#/friends">${d.on ? "Add a friend" : "Open Friends"}</a>`;
}
const pickRow = (href, pic, title, sub) => `<a class="friend-row" href="${href}">${pic}<span><b>${esc(title)}</b><small>${esc(sub)}</small></span></a>`;
/** #/swap on its own: what it is, and your swap with each friend. */
async function swapStart(main, alive, cleanup) {
  const load = async () => {
    const [empty, d] = [await nobody(), await api("/api/gifts").catch(() => null)];
    if (!alive()) return;
    const says = (f) => { const got = d?.swaps.find((s) => s.friend === f.id), gave = d?.given?.find((s) => s.friend === f.id); return got ? `Gave you ${got.title}. Listen, then rate it` : gave ? `Is listening to ${gave.title}` : "Start a swap"; };
    main.innerHTML = `<div class="page swap-page">${subHead("Album swap")}<h1 class="page-title">Album swap</h1><p class="lede">You give a friend an album, they give you one. Every week, one each. Listen, then say what you think.</p>${empty ?? `<h2 class="shelf-title">With</h2>${pals().map((f) => pickRow(`#/swap/${esc(f.id)}`, people.avatar(f.name, { id: f.id }), f.name, says(f))).join("")}`}</div>`;
  };
  watch(cleanup, load);
  await load();
}
export async function swap(main, fid, alive, cleanup) {
  if (!fid) return swapStart(main, alive, cleanup);
  const draw = (d) => {
    const theirs = d.swaps.filter((s) => !s.mine), mine = d.swaps.filter((s) => s.mine), now = theirs[0];
    const open = (s) => (s.album_id ? `href="#/album/${esc(s.album_id)}"` : `href="#/search/${encodeURIComponent(`${s.title} ${s.artist}`)}"`);
    const row = (s) => `<li><a ${open(s)}>${coverHTML(s.cover)}<span><b>${esc(s.title)}</b><small>${esc(s.artist)}, ${date(s.at)}</small>${s.why ? `<q>${esc(s.why)}</q>` : ""}</span></a>${s.stars ? `<div>${starsHTML(s.stars)}${s.said ? `<q>${esc(s.said)}</q>` : ""}</div>` : `<small>${s.mine ? "Not rated yet" : `<button class="ghost small" data-rate="${esc(s.id)}">Rate it</button>`}</small>`}</li>`;
    main.innerHTML = `<div class="page swap-page">${subHead("Album swap")}<h1 class="page-title">You and ${esc(d.name)}</h1><p class="lede">One album each, every week. Listen, then say what you think.</p>
      ${now && !now.stars ? `<div class="swap-now"><a ${open(now)}>${coverHTML(now.cover)}</a><div><small>${esc(d.name)} gave you</small><h2>${esc(now.title)}</h2><p>${esc(now.artist)}</p>${now.why ? `<p class="hand">${esc(now.why)}</p>` : ""}<p class="lineup-acts"><a class="pill" ${open(now)}>Listen</a><button class="ghost" data-rate="${esc(now.id)}">Rate it</button></p></div></div>` : ""}
      <section class="block"><h2>${mine[0] && !mine[0].stars && Date.now() / 1000 - mine[0].at < 6 * 86400 ? `${esc(d.name)} is on ${esc(mine[0].title)}` : `Your turn to give one`}</h2><p>Open any album and pick <b>Give to a friend</b>. <a href="#/search"><b>Find an album</b></a></p></section>
      ${mine.length ? `<h2 class="shelf-title">You gave</h2><ul class="swap-list">${mine.map(row).join("")}</ul>` : ""}${theirs.length ? `<h2 class="shelf-title">You got</h2><ul class="swap-list">${theirs.map(row).join("")}</ul>` : ""}</div>`;
  };
  const load = async () => { const d = await api(`/api/swaps/${fid}`); if (alive()) draw(d); };
  watch(cleanup, load);
  await load();
  main.onclick = (e) => {
    const b = e.target.closest("[data-rate]");
    if (!b) return;
    const d = openDialog("rate-dialog", "sift-dialog");
    let n = 0;
    const show = () => { $(".rate-stars", d).innerHTML = [1, 2, 3, 4, 5].map((i) => `<button type="button" data-n="${i}" class="${i <= n ? "on" : ""}" aria-label="${i} of 5" aria-pressed="${i === n}">${icon("i-star")}</button>`).join(""); $(".pill", d).disabled = !n; };
    d.innerHTML = `<form method="dialog"><h2>What did you think?</h2><div class="rate-stars"></div><textarea name="said" rows="3" maxlength="280" placeholder="Track 4 though" aria-label="What you thought"></textarea><div class="dialog-actions"><button type="button" class="ghost" data-close>Cancel</button><button class="pill">Send</button></div></form>`;
    show();
    d.onclick = (x) => { const y = x.target.closest("button"); if (y?.dataset.n) { n = Number(y.dataset.n); show(); } if (y?.dataset.close !== undefined) d.close(); };
    $("form", d).onsubmit = async (x) => { x.preventDefault(); const r = await attempt(() => post(`/api/swaps/${fid}/${b.dataset.rate}/rate`, { stars: n, said: d.querySelector("textarea").value })); if (r) { d.close(); if (alive()) draw(r); } };
    d.showModal();
  };
}
/** The friends you can give this album to. */
export function giveMenu(anchor, a, id) {
  const list = pals();
  if (!list.length) return toast("Add a friend first (Friends, in the top bar)");
  openMenu(anchor, [{ label: "Give this album to" }, ...list.map((f) => ({ text: f.name, run: () => {
    const d = openDialog("give-dialog", "sift-dialog");
    d.innerHTML = `<form method="dialog"><h2>${esc(a.name)}, for ${esc(f.name)}</h2><textarea rows="3" maxlength="280" placeholder="Why this one" aria-label="Why this one"></textarea><div class="dialog-actions"><button type="button" class="ghost" data-close>Cancel</button><button class="pill">Give it</button></div></form>`;
    $("[data-close]", d).onclick = () => d.close();
    $("form", d).onsubmit = async (e) => { e.preventDefault(); if (await attempt(() => post(`/api/swaps/${f.id}`, { title: a.name, artist: a.artists?.[0] ?? "", album_id: id, cover: a.cover, why: $("textarea", d).value }))) { d.close(); toast(`${f.name} has ${a.name} to listen to`, { action: "Show", run: () => (location.hash = `#/swap/${f.id}`) }); } };
    d.showModal();
  } }))]);
}

// ---------- battles ----------
const left = (at) => { const h = Math.max(0, (at * 1000 - Date.now()) / 36e5); return h > 36 ? plural(Math.round(h / 24), "day") : h > 1 ? plural(Math.round(h), "hour") : "less than an hour"; };
/** #/battle on its own: what it is, and how it stands in each of your groups. */
async function battleStart(main, alive, cleanup) {
  const load = async () => {
    const [empty, d] = [await nobody(), await api("/api/gifts").catch(() => null)];
    if (!alive()) return;
    const groups = people.friends().groups ?? [], now = (g) => d?.battles[g.id];
    const says = (g) => (now(g) === "songs" ? "On now: send your song" : now(g) === "votes" ? "On now: time to vote" : g.mine ? "Start one" : now(g) ? "See how the last one ended" : "Whoever made the group starts it");
    const on = (g) => now(g) && now(g) !== "done", list = [...groups].sort((a, b) => !!on(b) - !!on(a) || b.mine - a.mine);
    main.innerHTML = `<div class="page battle-page">${subHead("Playlist battle")}<h1 class="page-title">Playlist battle</h1><p class="lede">A theme, one secret song from everyone in a group, and a vote for the best one.</p>${empty ?? `${list.length ? `<h2 class="shelf-title">Your groups</h2>${list.map((g) => pickRow(`#/battle/${esc(g.id)}`, groupPic(g), g.name, says(g))).join("")}` : `<p class="empty">Battles happen in a group. Make one with at least one friend.</p>`}<p class="lineup-acts"><button class="${list.length ? "ghost" : "pill"}" data-group>Make a group</button></p>`}</div>`;
    $("[data-group]", main)?.addEventListener("click", newGroup);
  };
  watch(cleanup, load);
  await load();
}
export async function battle(main, gid, alive, cleanup) {
  if (!gid) return battleStart(main, alive, cleanup);
  const base = `/api/battles/${gid}`;
  let d;
  const draw = () => {
    const b = d.battles[0], on = b && b.state !== "done", past = d.battles.filter((x) => x.state === "done");
    const song = (s, more = "", at = null) => `<button class="battle-song" ${at === null ? "disabled" : `data-hear="${at}"`}>${coverHTML(s.cover)}<span><b>${esc(s.title)}</b><small>${esc(artists(s))}</small></span></button>${more}`;
    const tie = (x) => { const top = x.result.filter((r) => r.votes === x.result[0].votes); return !x.result[0].votes ? "Nobody voted." : top.length > 1 ? `It's a tie between ${top.map((r) => esc(r.who)).join(" and ")}.` : ""; };
    const podium = (x) => `${tie(x) ? `<p class="page-sub">${tie(x)}</p>` : ""}<ol class="battle-out">${x.result.map((r) => `<li${r.votes && r.votes === x.result[0].votes ? ' class="won"' : ""}>${song(x.songs[r.at], `<em>${esc(r.who)}</em><b>${plural(r.votes, "vote")}</b>`, `${x.id}.${r.at}`)}</li>`).join("")}</ol>`;
    main.innerHTML = `<div class="page battle-page">${subHead("Playlist battle")}<h1 class="page-title">${on ? esc(b.theme) : "Playlist battle"}</h1><p class="page-sub"><a href="#/messages/group-${gid}"><b>${esc(d.name)}</b></a></p>
      ${!on ? "" : b.state === "songs" ? `<p class="lede">Send one song that fits. Nobody sees whose is whose until the votes are in. ${b.sent} of ${b.people} sent, ${left(b.ends)} left.</p>${b.mine ? `<h2 class="shelf-title">Yours</h2><div class="battle-mine">${song(b.mine)}</div>` : ""}<button class="${b.mine ? "ghost" : "pill"}" data-enter>${b.mine ? "Change it" : "Pick your song"}</button>`
        : `<p class="lede">Listen, then vote for your favorite. ${b.votes} of ${b.people} voted, ${left(b.ends)} left.</p><button class="ghost" data-all>${icon("i-play")}Play them all</button><ol class="battle-vote">${b.songs.map((s, i) => `<li>${song(s, i === b.own ? "<small>Yours</small>" : `<button class="${b.vote === i ? "pill" : "ghost"} small" data-vote="${i}" aria-pressed="${b.vote === i}">${b.vote === i ? "Your vote" : "Vote"}</button>`, `${b.id}.${i}`)}</li>`).join("")}</ol>`}
      ${on && b.host ? `<p class="lineup-acts"><button class="ghost small" data-next>${b.state === "songs" ? "Start the vote now" : "Count the votes now"}</button>${b.weekly ? `<button class="ghost small" data-stop>Stop doing this every week</button>` : ""}</p>` : ""}
      ${on ? "" : d.mine ? `<form class="block battle-new"><h2>${past.length ? "Next theme" : "Start one"}</h2><p>Everyone in ${esc(d.name)} sends a song in secret, then the group votes. Three days to send, two to vote, or sooner when everyone's done.</p><label class="field">Theme<input name="theme" maxlength="80" placeholder="Leave empty and Pulsar picks one"></label><label class="switch"><input type="checkbox" name="weekly"> A new theme every week</label><button class="pill">Start</button></form>` : `<p class="empty">Whoever made ${esc(d.name)} starts the battles, because their PC collects the songs.</p>`}
      ${past.map((x) => `<h2 class="shelf-title">${esc(x.theme)}</h2>${x.result.length ? podium(x) : `<p class="empty">Not enough songs came in.</p>`}`).join("")}</div>`;
  };
  const load = async () => { if (main.contains(document.activeElement?.closest?.("input"))) return; const r = await api(base); if (alive()) { d = r; draw(); } };
  watch(cleanup, load);
  await load();
  const does = async (fn) => { const r = await attempt(fn); if (r && alive()) { d = r; draw(); } };
  main.onsubmit = (e) => { if (!e.target.matches(".battle-new")) return; e.preventDefault(); const f = e.target; does(() => post(base, { theme: f.theme.value, weekly: f.weekly.checked })); };
  main.onclick = async (e) => {
    const b = e.target.closest("button"), now = d.battles[0], x = b?.dataset;
    if (!b || !main.querySelector(".battle-page")) return;
    if (x.enter !== undefined) { const [t] = await pickSongs(now.theme, { one: true }); if (t) does(() => post(`${base}/${now.id}/enter`, store.clean(t))); }
    else if (x.vote) does(() => post(`${base}/${now.id}/vote/${x.vote}`));
    else if (x.next !== undefined) does(() => post(`${base}/${now.id}/next`));
    else if (x.stop !== undefined) does(() => api(`${base}/${now.id}/weekly`, { method: "DELETE" }));
    else if (x.hear || x.all !== undefined) {
      const [id, at] = (x.hear ?? `${now.id}.0`).split("."), w = d.battles.find((y) => y.id === id), can = w.songs.filter((s) => s.id && !s.blocked);
      if (can.length) ctx.play(can, Math.max(0, can.indexOf(w.songs[at])), { shuffle: false, source: { href: `#/battle/${gid}`, title: w.theme, kind: "Playlist battle" } });
    }
  };
}

// ---------- on the Friends page ----------
export async function section(box) {
  const d = await api("/api/gifts").catch(() => null);
  if (!d || !box.isConnected) return;
  const news = d.tapes.filter((t) => t.from && !t.opened), groups = people.friends().groups ?? [];
  const fights = groups.filter((g) => d.battles[g.id] && d.battles[g.id] !== "done"), name = (id) => pals().find((f) => f.id === id)?.name ?? "A friend";
  const row = (href, i, title, sub) => `<a class="friend-row" href="${href}"><span class="avatar">${icon(i)}</span><span><b>${esc(title)}</b><small>${esc(sub)}</small></span></a>`;
  box.innerHTML = `<div class="shelf-head"><h2 class="shelf-title">Mixtapes and more</h2><a class="ghost small" href="#/mixtape">Make a mixtape</a></div>
    ${news.map((t) => row(`#/tape/${t.id}`, "i-heart", `${t.who} made you a mixtape`, "Unwrap it")).join("")}
    ${d.swaps.map((s) => row(`#/swap/${s.friend}`, "i-disc", `${name(s.friend)} gave you ${s.title}`, "Listen, then rate it")).join("")}
    ${fights.map((g) => row(`#/battle/${g.id}`, "i-star", `Battle in ${g.name}`, d.battles[g.id] === "songs" ? "Send your song" : "Time to vote")).join("")}
    ${d.tapes.length ? row("#/tapes", "i-library", "Your mixtapes", plural(d.tapes.length, "tape")) : ""}
    ${news.length + d.swaps.length + fights.length + d.tapes.length ? "" : `<p class="empty">A tape with two sides for one person, or <a href="#/swap"><b>an album for an album</b></a> each week. Groups can have <a href="#/battle"><b>playlist battles</b></a>.</p>`}`;
}
export const friendRows = (f) => [{ text: "Make them a mixtape", icon: "i-heart", run: () => (location.hash = `#/mixtape/${f.id}`) }, { text: "Album swap", icon: "i-disc", run: () => (location.hash = `#/swap/${f.id}`) }];

// ---------- voice notes ----------
let playing = null;
/** Someone's voice. Resolves when it's over (or can't play). */
export function hear(mid) {
  playing?.pause();
  const a = playing = new Audio(art(`/api/friends/voice/${mid}.mp3`));
  return new Promise((done) => { a.onended = () => done(true); a.onerror = () => { toast("The voice note isn't here yet. Try again in a moment."); done(false); }; a.onpause = () => a.ended || done(false); a.play().catch(() => done(false)); });
}
/** Records up to 10 seconds. button: shows it's on, and a second press stops it. */
export async function record(button) {
  if (button.stop) return void button.stop();
  if (!isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return void toast("Recording needs the PC app, or an https:// address on your phone");
  let mic;
  try { mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); } catch { return void toast("Pulsar can't use the microphone. Allow it, then try again."); }
  const rec = new MediaRecorder(mic), parts = [], began = performance.now();
  rec.ondataavailable = (e) => parts.push(e.data);
  const over = new Promise((done) => { rec.onstop = done; });
  button.classList.add("recording"); button.setAttribute("aria-label", "Stop recording");
  button.stop = () => rec.state === "recording" && rec.stop();
  const timer = setTimeout(button.stop, 10000), tick = setInterval(() => { button.dataset.left = Math.ceil(10 - (performance.now() - began) / 1000); if (!button.isConnected) button.stop(); }, 200);
  rec.start();
  await over;
  clearTimeout(timer); clearInterval(tick);
  mic.getTracks().forEach((x) => x.stop());
  button.stop = null; delete button.dataset.left;
  button.classList.remove("recording"); button.setAttribute("aria-label", "Record a voice note");
  const seconds = (performance.now() - began) / 1000;
  return seconds < 0.6 || !button.isConnected ? void toast("Tap once to start, and again to stop") : { blob: new Blob(parts, { type: rec.mimeType }), seconds: Math.min(10, seconds) };
}
export function sendVoice(fid, sound, text, track, start) {
  const form = new FormData();
  form.append("sound", sound.blob, "voice"); form.append("text", text);
  if (track) form.append("track", JSON.stringify(store.clean(track)));
  if (start) form.append("start", start);
  return api(`/api/friends/${fid}/voice`, { method: "POST", form });
}

// ---------- a playlist as a web page ----------
const PAGE_HOLDS = 150;  // songs: more, and the link gets too long for chat apps
/** The whole list packed small: it goes after the # of the link, which browsers never send to the site. */
export async function pack(name, tracks) {
  const rows = tracks.filter((t) => t.id?.startsWith("yt:")).slice(0, PAGE_HOLDS).map((t) => [t.id.slice(3), t.title.slice(0, 90), artists(t).slice(0, 60), Math.round(t.duration || 0)]);
  const raw = await new Response(new Blob([JSON.stringify([name.slice(0, 100), rows])]).stream().pipeThrough(new CompressionStream("deflate-raw"))).arrayBuffer();
  return btoa(Array.from(new Uint8Array(raw), (b) => String.fromCharCode(b)).join("")).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
export async function linkFor(name, tracks) {
  const can = tracks.filter((t) => t.id?.startsWith("yt:")), rest = tracks.length - can.length, first = can.length > PAGE_HOLDS ? `, the first ${PAGE_HOLDS} songs` : "";
  if (!can.length) return toast("None of these songs are on YouTube, so other people couldn't play them");
  const [{ url }, code] = await Promise.all([api("/api/list-page").catch(() => ({})), pack(name, tracks)]);
  const page = url && `${url}#${code}`, yt = `https://www.youtube.com/watch_videos?video_ids=${can.slice(0, 50).map((t) => t.id.slice(3)).join(",")}`;
  const d = openDialog("link-dialog", "sift-dialog");
  d.innerHTML = `<h2>${esc(name)}, for anyone</h2><p class="page-sub">They don't need Pulsar or an account.${rest ? ` ${plural(rest, "song")} from other places stay${rest === 1 ? "s" : ""} out.` : ""}</p><div class="link-ways">
    ${page ? `<button data-copy="page">${icon("i-link")}<span><b>Copy a link to a page</b><small>Covers, titles and a player${first}. The songs are inside the link, so nothing is stored anywhere.</small></span></button>` : ""}
    <button data-copy="yt">${icon("i-yt")}<span><b>Copy a YouTube link</b><small>Opens as a queue on YouTube${can.length > 50 ? ", the first 50 songs" : ""}.</small></span></button>
    <button data-file>${icon("i-down")}<span><b>Save it as a web page</b><small>One file to send or put online${first}. It opens in any browser.</small></span></button></div><div class="dialog-actions"><button class="ghost" data-close>Close</button></div>`;
  d.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.copy) copyText(b.dataset.copy === "yt" ? yt : page, "Link copied");
    if (b.dataset.file !== undefined) {
      const html = (await (await fetch("list.html")).text()).replace("<!--songs-->", `<script>window.PACKED = "${code}";<\/script>`);
      const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([html], { type: "text/html" })), download: `${name.replace(/[^\p{L}\p{N} ,-]+/gu, "").trim() || "Playlist"}.html` });
      a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    }
    if (b.dataset.close !== undefined) d.close();
  };
  d.showModal();
}
